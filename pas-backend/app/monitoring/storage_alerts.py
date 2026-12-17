"""
Storage Monitoring & Alerting System

Monitors recorded-audio storage and system disk usage.
Triggers alerts at 75% capacity threshold for cleanup actions.
Integrates with dashboard and SNMP alerting.
"""

import asyncio
import os
import time
from pathlib import Path
import shutil
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Callable, List
from dataclasses import dataclass, field
from enum import Enum
import logging



# SNMP alerting
from .snmp_alerts import SNMPAlertManager, Alert, AlertSeverity, AlertCategory, get_alert_manager

logger = logging.getLogger("pas.storage_alerts")


class StorageAlertType(Enum):
    """Types of storage alerts"""
    DISK_HIGH_USAGE = "disk_high_usage"
    AUDIO_STORE_HIGH_USAGE = "audio_store_high_usage"
    AUDIO_STORAGE_FULL = "audio_storage_full"
    CLEANUP_RECOMMENDED = "cleanup_recommended"
    CLEANUP_COMPLETED = "cleanup_completed"


@dataclass
class StorageMetrics:
    """Storage metrics snapshot"""
    timestamp: datetime
    disk_usage_percent: float
    disk_total_gb: float
    disk_free_gb: float
    stored_total_bytes: int
    stored_audio_bytes: int
    stored_other_bytes: int
    recording_count: int
    tts_file_count: int
    oldest_recording_days: Optional[int] = None
    
    @property
    def disk_usage_threshold_reached(self) -> bool:
        return self.disk_usage_percent >= 75.0
    
    @property
    def stored_usage_gb(self) -> float:
        return self.stored_total_bytes / (1024**3)
    
    @property
    def audio_gb(self) -> float:
        return self.stored_audio_bytes / (1024**3)


@dataclass
class StorageAlert:
    """Storage-specific alert"""
    alert_type: StorageAlertType
    severity: AlertSeverity
    message: str
    metrics: StorageMetrics
    recommended_action: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    acknowledged: bool = False
    id: str = field(default_factory=lambda: f"STR-{int(datetime.utcnow().timestamp()*1000)}")


class StorageMonitor:
    """
    Monitors storage usage and triggers alerts
    
    Features:
    - Periodic disk and audio-storage checks
    - 75% threshold alerting
    - Dashboard integration
    - SNMP trap notifications
    - Automated cleanup recommendations
    """
    
    # Alert thresholds
    WARNING_THRESHOLD = 75.0   # 75% - cleanup recommended
    CRITICAL_THRESHOLD = 85.0  # 85% - urgent cleanup required
    EMERGENCY_THRESHOLD = 95.0 # 95% - system at risk
    
    # Default retention policies
    # Call recordings: 90 days
    # Pre-recorded TTS/IVR messages: NEVER (keep forever)
    DEFAULT_RECORDING_RETENTION_DAYS = 90
    DEFAULT_TTS_CACHE_DAYS = None  # None = never delete
    
    def __init__(
        self,
        check_interval_minutes: int = 5,
        recordings_dir: str = None,
        tts_model_dir: str = None,
        auto_cleanup_enabled: bool = False,
    ):
        self.check_interval = timedelta(minutes=check_interval_minutes)
        self.auto_cleanup_enabled = auto_cleanup_enabled

        # Audio lives on the local disk, not in object storage. This class used to talk to
        # MinIO — which is not deployed and never was in this product — so every check
        # dialled a host that does not exist, logged a connection error, and reported 0 GB.
        # Same questions, asked of the filesystem that actually holds the audio.
        self.recordings_dir = Path(
            recordings_dir
            or os.getenv("RECORDINGS_DIR")
            or (Path(__file__).resolve().parents[2] / "recordings")
        )
        self.tts_model_dir = Path(
            tts_model_dir
            or os.getenv("PIPER_MODEL_DIR")
            or (Path(__file__).resolve().parents[2] / "models" / "piper")
        )

        self._alert_manager: Optional[SNMPAlertManager] = None
        self._monitoring_task: Optional[asyncio.Task] = None
        self._alert_history: List[StorageAlert] = []
        self._max_history = 100
        
        # Callbacks for dashboard integration
        self._alert_callbacks: List[Callable[[StorageAlert], None]] = []
        self._current_metrics: Optional[StorageMetrics] = None
        self._last_alert_time: Optional[datetime] = None
        self._alert_cooldown = timedelta(minutes=30)  # Don't spam alerts
        
    async def get_disk_metrics(self) -> Dict[str, float]:
        """Get system disk usage metrics"""
        try:
            # Get disk usage for root filesystem
            disk = shutil.disk_usage("/")
            total_gb = disk.total / (1024**3)
            free_gb = disk.free / (1024**3)
            used_percent = (disk.used / disk.total) * 100
            
            return {
                "total_gb": round(total_gb, 2),
                "free_gb": round(free_gb, 2),
                "used_percent": round(used_percent, 2),
            }
        except Exception as e:
            logger.error(f"Failed to get disk metrics: {e}")
            return {"total_gb": 0, "free_gb": 0, "used_percent": 0}
    
    async def get_audio_storage_metrics(self) -> Dict[str, Any]:
        """Measure the recorded audio and TTS voices actually on this disk.

        Returns the same keys the old MinIO version did, so callers are unchanged — only
        the place we look has changed, from an object store that does not exist to the
        directories the audio is really written to.
        """
        empty = {
            "total_bytes": 0, "audio_bytes": 0, "other_bytes": 0,
            "recording_count": 0, "tts_file_count": 0, "oldest_recording_days": None,
        }
        try:
            total_bytes = audio_bytes = other_bytes = 0
            recording_count = tts_file_count = 0
            oldest_mtime: Optional[float] = None

            # Announcements recorded by officers over the IVR.
            if self.recordings_dir.is_dir():
                for f in self.recordings_dir.rglob("*"):
                    if not f.is_file():
                        continue
                    size = f.stat().st_size
                    total_bytes += size
                    if f.suffix.lower() in (".wav", ".mp3", ".ogg"):
                        audio_bytes += size
                        recording_count += 1
                        mtime = f.stat().st_mtime
                        if oldest_mtime is None or mtime < oldest_mtime:
                            oldest_mtime = mtime
                    else:
                        other_bytes += size

            # Piper voice models. Counted so the total reflects the disk, but NOT as
            # recordings — they are product assets and must never be offered for cleanup.
            if self.tts_model_dir.is_dir():
                for f in self.tts_model_dir.rglob("*"):
                    if f.is_file():
                        size = f.stat().st_size
                        total_bytes += size
                        audio_bytes += size
                        tts_file_count += 1

            oldest_days = None
            if oldest_mtime is not None:
                oldest_days = max(0, int((time.time() - oldest_mtime) / 86400))

            return {
                "total_bytes": total_bytes,
                "audio_bytes": audio_bytes,
                "other_bytes": other_bytes,
                "recording_count": recording_count,
                "tts_file_count": tts_file_count,
                "oldest_recording_days": oldest_days,
            }
        except Exception as e:
            logger.error(f"Failed to measure audio storage: {e}")
            return empty

    async def collect_metrics(self) -> StorageMetrics:
        """Collect all storage metrics"""
        disk = await self.get_disk_metrics()
        audio = await self.get_audio_storage_metrics()
        
        metrics = StorageMetrics(
            timestamp=datetime.utcnow(),
            disk_usage_percent=disk["used_percent"],
            disk_total_gb=disk["total_gb"],
            disk_free_gb=disk["free_gb"],
            stored_total_bytes=audio["total_bytes"],
            stored_audio_bytes=audio["audio_bytes"],
            stored_other_bytes=audio["other_bytes"],
            recording_count=audio["recording_count"],
            tts_file_count=audio["tts_file_count"],
            oldest_recording_days=audio["oldest_recording_days"],
        )
        
        self._current_metrics = metrics
        return metrics
    
    def _determine_severity(self, disk_percent: float) -> AlertSeverity:
        """Determine alert severity based on usage"""
        if disk_percent >= self.EMERGENCY_THRESHOLD:
            return AlertSeverity.CRITICAL
        elif disk_percent >= self.CRITICAL_THRESHOLD:
            return AlertSeverity.MAJOR
        elif disk_percent >= self.WARNING_THRESHOLD:
            return AlertSeverity.WARNING
        return AlertSeverity.INFO
    
    async def check_and_alert(self) -> Optional[StorageAlert]:
        """Check storage and trigger alerts if needed
        
        Monitors:
        - System disk usage (75%, 85%, 95% thresholds)
        - audio storage (75% of 5GB = 4GB threshold)
        """
        metrics = await self.collect_metrics()
        
        # Check audio storage threshold (5GB max, alert at 75% = 4GB)
        AUDIO_BUDGET_GB = 5.0
        AUDIO_ALERT_THRESHOLD_GB = 4.0  # 75% of 5GB
        stored_usage_gb = metrics.stored_usage_gb
        
        # Over the audio budget?
        audio_threshold_reached = stored_usage_gb >= AUDIO_ALERT_THRESHOLD_GB
        
        # Check if we're above any threshold
        if not metrics.disk_usage_threshold_reached and not audio_threshold_reached:
            return None
        
        # Use the higher of disk % or audio-budget % for severity
        audio_usage_percent = (stored_usage_gb / AUDIO_BUDGET_GB) * 100 if AUDIO_BUDGET_GB > 0 else 0
        alert_percent = max(metrics.disk_usage_percent, audio_usage_percent)
        
        # Check cooldown to prevent alert spam
        if self._last_alert_time and (datetime.utcnow() - self._last_alert_time) < self._alert_cooldown:
            logger.debug("Storage alert in cooldown period, skipping")
            return None
        
        severity = self._determine_severity(alert_percent)
        
        # Build alert message based on what triggered it
        if audio_threshold_reached and not metrics.disk_usage_threshold_reached:
            # Audio-storage specific alert
            if audio_usage_percent >= 90:
                message = f"CRITICAL: Audio storage at {audio_usage_percent:.1f}% ({stored_usage_gb:.2f}GB/5GB) - Audio storage nearly full!"
                action = "URGENT: Delete old call recordings or expand Audio storage"
                alert_type = StorageAlertType.AUDIO_STORAGE_FULL
            elif audio_usage_percent >= 80:
                message = f"Audio storage critical at {audio_usage_percent:.1f}% ({stored_usage_gb:.2f}GB/5GB)"
                action = f"Delete call recordings older than {self.DEFAULT_RECORDING_RETENTION_DAYS} days"
                alert_type = StorageAlertType.CLEANUP_RECOMMENDED
            else:
                message = f"Audio storage warning at {audio_usage_percent:.1f}% ({stored_usage_gb:.2f}GB/5GB) - 75% threshold reached"
                action = f"Consider deleting old call recordings ({metrics.recording_count} files, {metrics.audio_gb:.2f}GB audio)"
                alert_type = StorageAlertType.AUDIO_STORE_HIGH_USAGE
        elif metrics.disk_usage_percent >= self.EMERGENCY_THRESHOLD:
            message = f"CRITICAL: System storage at {metrics.disk_usage_percent:.1f}% - System at risk!"
            action = "Immediate action required: Delete old recordings or expand storage"
            alert_type = StorageAlertType.AUDIO_STORAGE_FULL
        elif metrics.disk_usage_percent >= self.CRITICAL_THRESHOLD:
            message = f"System storage critical at {metrics.disk_usage_percent:.1f}% - Cleanup urgently needed"
            action = f"Backup and remove recordings older than {self.DEFAULT_RECORDING_RETENTION_DAYS} days"
            alert_type = StorageAlertType.CLEANUP_RECOMMENDED
        else:
            message = f"Storage warning at {metrics.disk_usage_percent:.1f}% - Plan cleanup soon"
            action = f"Consider backing up {metrics.recording_count} recordings ({metrics.audio_gb:.2f}GB)"
            alert_type = StorageAlertType.DISK_HIGH_USAGE
        
        # Add audio details if it's the primary concern
        if audio_threshold_reached and metrics.audio_gb > 0:
            message += f" | Note: Pre-recorded messages preserved, only call recordings can be deleted"
        
        alert = StorageAlert(
            alert_type=alert_type,
            severity=severity,
            message=message,
            metrics=metrics,
            recommended_action=action,
        )
        
        # Add to history
        self._alert_history.append(alert)
        if len(self._alert_history) > self._max_history:
            self._alert_history.pop(0)
        
        self._last_alert_time = datetime.utcnow()
        
        # Notify callbacks (dashboard)
        for callback in self._alert_callbacks:
            try:
                callback(alert)
            except Exception as e:
                logger.error(f"Alert callback failed: {e}")
        
        # Send SNMP trap
        await self._send_snmp_alert(alert)
        
        logger.warning(f"Storage alert triggered: {message}")
        return alert
    
    async def _send_snmp_alert(self, alert: StorageAlert):
        """Send SNMP trap for storage alert"""
        try:
            manager = get_alert_manager()
            if not manager:
                return
            
            # Calculate audio-budget percentage
            audio_budget_gb = 5.0
            stored_usage_gb = alert.metrics.stored_usage_gb
            audio_percent = (stored_usage_gb / audio_budget_gb) * 100 if audio_budget_gb > 0 else 0
            
            await manager.send_alert(Alert(
                name=f"STORAGE_{alert.alert_type.value.upper()}",
                severity=alert.severity,
                category=AlertCategory.PERFORMANCE,
                message=alert.message,
                source="pas-storage-monitor",
                details={
                    "disk_usage_percent": alert.metrics.disk_usage_percent,
                    "disk_free_gb": alert.metrics.disk_free_gb,
                    "stored_usage_gb": stored_usage_gb,
                    "audio_budget_gb": audio_budget_gb,
                    "audio_percent": round(audio_percent, 1),
                    "audio_gb": alert.metrics.audio_gb,
                    "recording_count": alert.metrics.recording_count,
                    "prerecorded_count": alert.metrics.tts_file_count,
                    "note": "Pre-recorded messages are NEVER deleted",
                    "recommended_action": alert.recommended_action,
                }
            ))
        except Exception as e:
            logger.error(f"Failed to send SNMP alert: {e}")
    
    async def cleanup_old_files(self,
                                recording_days: int = None,
                                tts_days: int = None,
                                dry_run: bool = True) -> Dict[str, Any]:
        """
        Delete old call recordings from the local recordings directory.

        IMPORTANT: only officer call recordings are ever deleted. The IVR / TTS prompts are
        product assets — a station whose prompts got cleaned up is a station whose IVR plays
        silence — so the voice-model directory is not even walked here.

        Args:
            recording_days: delete call recordings older than X days (default: 90)
            tts_days: ignored — pre-recorded prompts are kept forever
            dry_run: if True, only report what *would* be deleted
        """
        recording_days = recording_days or self.DEFAULT_RECORDING_RETENTION_DAYS
        cutoff = time.time() - (recording_days * 86400)

        deleted_count = 0
        freed_bytes = 0
        deleted_files: List[Dict[str, Any]] = []
        errors: List[str] = []
        preserved_count = 0

        if not self.recordings_dir.is_dir():
            return {
                "dry_run": dry_run, "deleted": 0, "freed_bytes": 0, "freed_gb": 0.0,
                "files": [], "preserved": 0,
                "errors": [f"recordings directory not found: {self.recordings_dir}"],
            }

        try:
            for f in self.recordings_dir.rglob("*"):
                if not f.is_file() or f.suffix.lower() not in (".wav", ".mp3", ".ogg"):
                    continue

                stat = f.stat()
                if stat.st_mtime >= cutoff:
                    preserved_count += 1
                    continue

                entry = {
                    "path": str(f),
                    "size": stat.st_size,
                    "reason": f"call recording older than {recording_days} days",
                    "last_modified": datetime.utcfromtimestamp(stat.st_mtime).isoformat(),
                }
                if dry_run:
                    deleted_files.append(entry)
                else:
                    try:
                        f.unlink()
                        deleted_count += 1
                        freed_bytes += stat.st_size
                        deleted_files.append(entry)
                    except Exception as e:
                        errors.append(f"{f}: {e}")
        except Exception as e:
            errors.append(str(e))

        if dry_run:
            freed_bytes = sum(x["size"] for x in deleted_files)
            deleted_count = len(deleted_files)

        return {
            "dry_run": dry_run,
            "deleted": deleted_count,
            "freed_bytes": freed_bytes,
            "freed_gb": round(freed_bytes / (1024**3), 3),
            "files": deleted_files,
            "preserved": preserved_count,
            "errors": errors,
        }

    async def _send_cleanup_alert(self, result: Dict[str, Any]):
        """Send alert about completed cleanup"""
        try:
            manager = get_alert_manager()
            if not manager:
                return
            
            await manager.send_alert(Alert(
                name="STORAGE_CLEANUP_COMPLETED",
                severity=AlertSeverity.INFO,
                category=AlertCategory.PERFORMANCE,
                message=f"Storage cleanup completed: {result['deleted_count']} files deleted, {result['freed_gb']:.2f}GB freed",
                source="pas-storage-monitor",
                details=result
            ))
        except Exception as e:
            logger.error(f"Failed to send cleanup alert: {e}")
    
    def on_alert(self, callback: Callable[[StorageAlert], None]):
        """Register callback for storage alerts"""
        self._alert_callbacks.append(callback)
    
    def get_current_metrics(self) -> Optional[StorageMetrics]:
        """Get latest metrics snapshot"""
        return self._current_metrics
    
    def get_alert_history(self, limit: int = 50) -> List[StorageAlert]:
        """Get recent alert history"""
        return self._alert_history[-limit:]
    
    async def start_monitoring(self):
        """Start background monitoring loop"""
        if self._monitoring_task and not self._monitoring_task.done():
            logger.warning("Storage monitoring already running")
            return
        
        logger.info(f"Starting storage monitoring (interval: {self.check_interval.total_seconds()}s)")
        self._monitoring_task = asyncio.create_task(self._monitoring_loop())
    
    async def stop_monitoring(self):
        """Stop background monitoring"""
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
            self._monitoring_task = None
            logger.info("Storage monitoring stopped")
    
    async def _monitoring_loop(self):
        """Background monitoring loop"""
        while True:
            try:
                await self.check_and_alert()
            except Exception as e:
                logger.error(f"Storage monitoring error: {e}")
            
            try:
                await asyncio.sleep(self.check_interval.total_seconds())
            except asyncio.CancelledError:
                break


# Global storage monitor instance
_storage_monitor: Optional[StorageMonitor] = None


def get_storage_monitor() -> StorageMonitor:
    """Get or create global storage monitor instance"""
    global _storage_monitor
    if _storage_monitor is None:
        _storage_monitor = StorageMonitor()
    return _storage_monitor


def init_storage_monitor(**kwargs) -> StorageMonitor:
    """Initialize global storage monitor with custom settings"""
    global _storage_monitor
    _storage_monitor = StorageMonitor(**kwargs)
    return _storage_monitor


async def check_storage_now() -> Optional[StorageAlert]:
    """Immediate storage check (for API endpoints)"""
    monitor = get_storage_monitor()
    return await monitor.check_and_alert()


async def get_storage_status() -> Dict[str, Any]:
    """Get current storage status for dashboard"""
    monitor = get_storage_monitor()
    metrics = monitor.get_current_metrics()
    
    if not metrics:
        metrics = await monitor.collect_metrics()
    
    return {
        "timestamp": metrics.timestamp.isoformat() if metrics else None,
        "disk": {
            "usage_percent": metrics.disk_usage_percent if metrics else 0,
            "total_gb": metrics.disk_total_gb if metrics else 0,
            "free_gb": metrics.disk_free_gb if metrics else 0,
            "status": "critical" if (metrics and metrics.disk_usage_percent >= 95) else
                     "warning" if (metrics and metrics.disk_usage_percent >= 75) else
                     "healthy",
        },
        "audio": {
            "total_gb": round(metrics.stored_total_bytes / (1024**3), 2) if metrics else 0,
            "audio_gb": round(metrics.stored_audio_bytes / (1024**3), 2) if metrics else 0,
            "recording_count": metrics.recording_count if metrics else 0,
            "tts_file_count": metrics.tts_file_count if metrics else 0,
            "oldest_recording_days": metrics.oldest_recording_days if metrics else None,
        },
        "thresholds": {
            "warning": StorageMonitor.WARNING_THRESHOLD,
            "critical": StorageMonitor.CRITICAL_THRESHOLD,
            "emergency": StorageMonitor.EMERGENCY_THRESHOLD,
        }
    }
