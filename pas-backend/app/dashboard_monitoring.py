"""
Dashboard Monitoring API

Provides aggregated monitoring data for the System Health dashboard screen.
Includes real-time metrics, health status, and recent logs.
"""

import asyncio
import time
import json
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta
from collections import deque

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Request
import asyncpg
import redis.asyncio as redis
import os

from .monitoring.health import HealthChecker, HealthStatus, to_dict as health_to_dict
from .monitoring.metrics import get_metrics_registry, REGISTRY
from prometheus_client.parser import text_string_to_metric_families

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard Monitoring"])

import socket
@router.get("/led-trigger")
async def trigger_led(msg: str):
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(msg.encode('utf-8'), ('127.0.0.1', 8081))
        sock.close()
        return {"status": "ok"}
    except Exception as e:
        return {"error": str(e)}

# In-memory log buffers (ring buffers)


def _iso_utc(ts) -> str:
    """One consistent timestamp for the dashboard: ISO-8601 UTC with a trailing 'Z'.

    Every log used to be formatted as bare 'HH:MM:SS.mmm' — no date, no timezone. The
    frontend could not build a real Date from that, so it replaced each row's time with
    the current fetch time: every log then showed the SAME timestamp. And the WebSocket
    path sent a different (ISO/UTC) format, so some rows showed UTC and others didn't.

    The buffers store naive UTC (datetime.utcnow) and Postgres stores naive UTC too, so we
    emit a full ISO instant and mark it 'Z'. The 'Z' is essential: a tz-less ISO string is
    parsed by browsers as LOCAL time, which would shift every clock by the UTC offset.
    """
    if isinstance(ts, datetime):
        return ts.strftime('%Y-%m-%dT%H:%M:%S.') + f"{ts.microsecond // 1000:03d}Z"
    return str(ts)


# Stores last 1000 logs for dashboard display
_api_logs: deque = deque(maxlen=1000)
_api_log_id: int = 0

_freeswitch_logs: deque = deque(maxlen=1000)
_freeswitch_log_id: int = 0

_call_logs: deque = deque(maxlen=1000)
_alert_logs: deque = deque(maxlen=1000)
_call_log_id: int = 0
_alert_log_id: int = 0


def add_api_log(method: str, path: str, status_code: int, duration_ms: float, client_ip: str = None):
    """Add an API request to the in-memory log buffer"""
    global _api_log_id
    _api_log_id += 1
    
    log_entry = {
        'id': f"api_{_api_log_id}",
        'timestamp': datetime.utcnow(),
        'level': 'ERROR' if status_code >= 500 else 'WARN' if status_code >= 400 else 'INFO',
        'message': f"{method} {path} - {status_code} ({duration_ms:.1f}ms)",
        'method': method,
        'path': path,
        'status_code': status_code,
        'duration_ms': duration_ms,
        'client_ip': client_ip,
        'source': 'api',
    }
    
    _api_logs.append(log_entry)
    return log_entry


def add_freeswitch_log(message: str, level: str = 'INFO', call_uuid: str = None, event_type: str = None):
    """Add a FreeSWITCH event/log to the in-memory log buffer"""
    global _freeswitch_log_id
    _freeswitch_log_id += 1
    
    log_entry = {
        'id': f"fs_{_freeswitch_log_id}",
        'timestamp': datetime.utcnow(),
        'level': level,
        'message': message,
        'call_uuid': call_uuid,
        'event_type': event_type,
        'source': 'freeswitch',
    }
    
    _freeswitch_logs.append(log_entry)
    return log_entry


def add_alert_log(name: str, message: str, severity_name: str = 'INFO',
                  category: str = None, alert_id: str = None):
    """Record a triggered SNMP/system alert in the Live System Logs buffer.

    Called from SNMPAlertManager.send_alert for EVERY alert (even in mock mode /
    with no NMS configured), so operators see alerts in-product regardless of
    whether a trap actually left the box.
    """
    global _alert_log_id
    _alert_log_id += 1

    sev = (severity_name or 'INFO').upper()
    level = 'ERROR' if sev in ('CRITICAL', 'MAJOR') else 'WARN' if sev in ('WARNING', 'MINOR') else 'INFO'

    log_entry = {
        'id': f"alert_{_alert_log_id}",
        'timestamp': datetime.utcnow(),
        'level': level,
        'message': f"{name}: {message}" if name else message,
        'severity': sev,
        'category': category,
        'alert_id': alert_id,
        'source': 'alert',
    }

    _alert_logs.append(log_entry)
    return log_entry


def add_call_log(message: str, level: str = 'INFO', call_uuid: str = None, pin: str = None, zone: str = None, status: str = None):
    """Add a call/IVR event log to the in-memory log buffer"""
    global _call_log_id
    _call_log_id += 1
    
    log_entry = {
        'id': f"call_{_call_log_id}",
        'timestamp': datetime.utcnow(),
        'level': level,
        'message': message,
        'call_uuid': call_uuid,
        'pin': pin,
        'zone': zone,
        'status': status,
        'source': 'call',
    }
    
    _call_logs.append(log_entry)
    return log_entry

# Connection pools
_db_pool: Optional[asyncpg.Pool] = None
_redis_client: Optional[redis.Redis] = None

async def get_db_pool() -> asyncpg.Pool:
    global _db_pool
    if _db_pool is None:
        _db_pool = await asyncpg.create_pool(os.getenv('DATABASE_URL'))
    return _db_pool

async def get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.from_url(os.getenv('REDIS_URL', 'redis://redis:6379'))
    return _redis_client


class DashboardMonitoringService:
    """Service to aggregate monitoring data for dashboard"""
    
    def __init__(self):
        self.health_checker = HealthChecker()
        self._cache: Dict[str, Any] = {}
        self._cache_time: Dict[str, float] = {}
        self._cache_ttl = 5  # 5 second cache for most data
    
    def _get_cached(self, key: str) -> Optional[Any]:
        if key in self._cache and time.time() - self._cache_time.get(key, 0) < self._cache_ttl:
            return self._cache[key]
        return None
    
    def _set_cached(self, key: str, value: Any):
        self._cache[key] = value
        self._cache_time[key] = time.time()
    
    async def get_global_health(self) -> Dict[str, Any]:
        """Get global health score and summary"""
        cached = self._get_cached('global_health')
        if cached:
            return cached
        
        health = await self.health_checker.check_all()
        
        # Calculate health score (0-100)
        total = len(health.components)
        healthy = sum(1 for c in health.components if c.status == HealthStatus.HEALTHY)
        degraded = sum(1 for c in health.components if c.status == HealthStatus.DEGRADED)
        
        score = int((healthy / total) * 100) if total > 0 else 0
        
        # Calculate uptime from database
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT MIN(created_at) as first_log FROM announcement_logs"
                )
                if row and row['first_log']:
                    uptime_delta = datetime.utcnow() - row['first_log']
                    uptime_days = uptime_delta.days
                    uptime_hours = uptime_delta.seconds // 3600
                    uptime_str = f"{uptime_days}d {uptime_hours:02d}h"
                else:
                    uptime_str = "0d 00h"
        except:
            uptime_str = "N/A"
        
        result = {
            "score": score,
            "change": "+0.0",  # Could calculate from historical data
            "uptime": uptime_str,
            "active_nodes": f"{healthy}/{total}",
            "latency": int(health.response_time_ms),
            "status": health.status.value,
            "last_check": health.timestamp,
        }
        
        self._set_cached('global_health', result)
        return result
    
    async def get_infrastructure_nodes(self) -> List[Dict[str, Any]]:
        """Get infrastructure component statuses"""
        cached = self._get_cached('infrastructure')
        if cached:
            return cached
        
        health = await self.health_checker.check_all()
        nodes = []
        
        # Map health components to dashboard nodes
        for component in health.components:
            node = self._component_to_node(component)
            if node:
                nodes.append(node)
        
        # Add virtual nodes for services that don't have direct health checks
        nodes.extend(await self._get_service_nodes())
        
        self._set_cached('infrastructure', nodes)
        return nodes
    
    def _component_to_node(self, component) -> Optional[Dict[str, Any]]:
        """Convert health component to dashboard node format"""
        
        node_map = {
            'database': {
                'id': 'database',
                'name': 'PostgreSQL',
                'subtitle': 'Primary Database',
                'icon': 'database',
            },
            'redis': {
                'id': 'redis',
                'name': 'Redis Cache',
                'subtitle': 'Session & Lock Store',
                'icon': 'memory',
            },
            'disk': {
                'id': 'disk',
                'name': 'System Disk',
                'subtitle': 'Local Storage',
                'icon': 'hard_drive',
            },
            'memory': {
                'id': 'memory',
                'name': 'System Memory',
                'subtitle': 'RAM Usage',
                'icon': 'memory_alt',
            },
        }
        
        if component.name not in node_map:
            return None
        
        config = node_map[component.name]
        
        # Determine status
        if component.status == HealthStatus.HEALTHY:
            status = 'ONLINE'
            status_color = 'success'
        elif component.status == HealthStatus.DEGRADED:
            status = 'DEGRADED'
            status_color = 'warning'
        else:
            status = 'OFFLINE'
            status_color = 'error'
        
        node = {
            'id': config['id'],
            'name': config['name'],
            'subtitle': config['subtitle'],
            'status': status,
            'status_color': status_color,
            'response_time_ms': round(component.response_time_ms, 2),
            'message': component.message,
            'details': component.details,
        }
        
        # Add component-specific metrics
        if component.name == 'database':
            node['metrics'] = [
                {'label': 'Response Time', 'value': f"{node['response_time_ms']}ms", 'percentage': min(node['response_time_ms'] / 10, 100)},
            ]
            if component.details:
                node['stats'] = [
                    {'label': 'Version', 'value': component.details.get('version', 'N/A')},
                    {'label': 'Mode', 'value': component.details.get('mode', 'standalone')},
                ]
        
        elif component.name == 'redis':
            node['metrics'] = [
                {'label': 'Response Time', 'value': f"{node['response_time_ms']}ms", 'percentage': min(node['response_time_ms'] / 5, 100)},
            ]
            if component.details:
                node['stats'] = [
                    {'label': 'Version', 'value': component.details.get('version', 'N/A')},
                ]
        
        elif component.name == 'disk':
            if component.details:
                used_pct = component.details.get('used_percent', 0)
                node['metrics'] = [
                    {'label': 'Disk Usage', 'value': f"{used_pct:.1f}%", 'percentage': used_pct},
                ]
                node['stats'] = [
                    {'label': 'Free', 'value': f"{component.details.get('free_gb', 0):.1f}GB"},
                ]
        
        elif component.name == 'memory':
            if component.details:
                used_pct = component.details.get('percent', 0)
                node['metrics'] = [
                    {'label': 'Memory Usage', 'value': f"{used_pct}%", 'percentage': used_pct},
                ]
                node['stats'] = [
                    {'label': 'Available', 'value': f"{component.details.get('available_mb', 0)}MB"},
                ]
        
        return node
    
    async def _get_service_nodes(self) -> List[Dict[str, Any]]:
        """Get virtual service nodes from Prometheus metrics"""
        nodes = []
        
        try:
            # Get metrics from Prometheus registry
            from prometheus_client import generate_latest
            metrics_text = generate_latest(REGISTRY).decode('utf-8')
            
            # Parse key metrics
            http_requests = 0
            error_rate = 0
            
            for family in text_string_to_metric_families(metrics_text):
                if family.name == 'http_requests_total':
                    for sample in family.samples:
                        http_requests += sample.value
                # Add more metrics as needed
            
            # API Gateway node
            nodes.append({
                'id': 'api',
                'name': 'API Gateway',
                'subtitle': 'FastAPI Backend',
                'status': 'ONLINE',
                'status_color': 'success',
                'isPrimary': True,
                'metrics': [
                    {'label': 'Total Requests', 'value': str(int(http_requests)), 'percentage': min(http_requests / 1000, 100)},
                ],
                'stats': [
                    {'label': 'Version', 'value': '3.1.0'},
                ],
            })
            
        except Exception as e:
            # Fallback if metrics parsing fails
            nodes.append({
                'id': 'api',
                'name': 'API Gateway',
                'subtitle': 'FastAPI Backend',
                'status': 'ONLINE',
                'status_color': 'success',
                'isPrimary': True,
            })
        
        # Add FreeSWITCH node (static for now until we have FS metrics)
        nodes.append({
            'id': 'freeswitch',
            'name': 'FreeSWITCH',
            'subtitle': 'Telephony Server',
            'status': 'ONLINE',
            'status_color': 'success',
            'metrics': [
                {'label': 'Active Calls', 'value': '0/100', 'percentage': 0},
            ],
        })
        
        # Add IVR node
        nodes.append({
            'id': 'ivr',
            'name': 'IVR Engine',
            'subtitle': 'ESL Event Handler',
            'status': 'ONLINE',
            'status_color': 'success',
            'stats': [
                {'label': 'Status', 'value': 'ACTIVE', 'status': 'success'},
            ],
        })
        
        return nodes
    
    async def get_recent_logs(self, limit: int = 50, source: str = None) -> List[Dict[str, Any]]:
        # "all" is a UI concept, not a source. Every branch below tests `source is None or
        # source == '<name>'`, so a literal "all" matched nothing and returned an empty
        # list — the dashboard only avoided it by omitting the param entirely.
        if source in (None, "", "all"):
            source = None
        """Get recent application logs from all sources"""
        try:
            all_logs = []
            
            # Get database logs (announcements) - always include unless filtering
            if source is None or source == 'database':
                pool = await get_db_pool()
                async with pool.acquire() as conn:
                    rows = await conn.fetch(
                        """
                        SELECT 
                            al.id,
                            al.call_uuid,
                            al.status,
                            al.created_at,
                            pk.name as officer_name,
                            z.zone_name
                        FROM announcement_logs al
                        LEFT JOIN passkeys pk ON al.passkey_id = pk.id
                        LEFT JOIN zones z ON al.zone_id = z.id
                        ORDER BY al.created_at DESC
                        LIMIT $1
                        """,
                        limit
                    )
                    
                    for row in rows:
                        timestamp = row['created_at']
                        timestamp_str = sort_key = _iso_utc(timestamp)
                        
                        if row['status'] == 'error':
                            level = 'ERROR'
                        elif row['status'] == 'pending':
                            level = 'WARN'
                        else:
                            level = 'INFO'
                        
                        all_logs.append({
                            'id': f"db_{row['id']}",
                            'timestamp': timestamp_str,
                            '_sort_key': sort_key,
                            'level': level,
                            'message': f"Announcement {row['status']} | Zone: {row['zone_name'] or 'N/A'} | Officer: {row['officer_name'] or 'Unknown'}",
                            'call_uuid': row['call_uuid'],
                            'zone': row['zone_name'],
                            'officer': row['officer_name'],
                            'source': 'database',
                        })
            
            # Get API logs from memory buffer
            if source is None or source == 'api':
                for log in list(_api_logs)[-limit:]:
                    timestamp = log['timestamp']
                    timestamp_str = sort_key = _iso_utc(timestamp)
                    
                    all_logs.append({
                        'id': log['id'],
                        'timestamp': timestamp_str,
                        '_sort_key': sort_key,
                        'level': log['level'],
                        'message': log['message'],
                        'source': 'api',
                        'method': log.get('method'),
                        'path': log.get('path'),
                        'status_code': log.get('status_code'),
                        'duration_ms': log.get('duration_ms'),
                    })
            
            # Get FreeSWITCH logs from memory buffer
            if source is None or source == 'freeswitch':
                for log in list(_freeswitch_logs)[-limit:]:
                    timestamp = log['timestamp']
                    timestamp_str = sort_key = _iso_utc(timestamp)
                    
                    all_logs.append({
                        'id': log['id'],
                        'timestamp': timestamp_str,
                        '_sort_key': sort_key,
                        'level': log['level'],
                        'message': log['message'],
                        'source': 'freeswitch',
                        'call_uuid': log.get('call_uuid'),
                        'event_type': log.get('event_type'),
                    })
            
            # Get Call logs from memory buffer
            if source is None or source == 'call':
                for log in list(_call_logs)[-limit:]:
                    timestamp = log['timestamp']
                    timestamp_str = sort_key = _iso_utc(timestamp)
                    
                    all_logs.append({
                        'id': log['id'],
                        'timestamp': timestamp_str,
                        '_sort_key': sort_key,
                        'level': log['level'],
                        'message': log['message'],
                        'source': 'call',
                        'call_uuid': log.get('call_uuid'),
                        'pin': log.get('pin'),
                        'zone': log.get('zone'),
                    })
            
            # Get triggered SNMP/system alerts from memory buffer
            if source is None or source == 'alert':
                for log in list(_alert_logs)[-limit:]:
                    timestamp = log['timestamp']
                    timestamp_str = sort_key = _iso_utc(timestamp)

                    all_logs.append({
                        'id': log['id'],
                        'timestamp': timestamp_str,
                        '_sort_key': sort_key,
                        'level': log['level'],
                        'message': log['message'],
                        'source': 'alert',
                        'severity': log.get('severity'),
                        'category': log.get('category'),
                        'alert_id': log.get('alert_id'),
                    })

            # Sort by timestamp (most recent first)
            all_logs.sort(key=lambda x: x['_sort_key'], reverse=True)
            
            # Remove sort key from output
            for log in all_logs:
                del log['_sort_key']
            
            return all_logs[:limit]
            
        except Exception as e:
            return [{
                'id': 'error_1',
                'timestamp': _iso_utc(datetime.utcnow()),
                'level': 'ERROR',
                'message': f'Failed to fetch logs: {str(e)}',
                'source': 'error',
            }]
    
    async def get_metrics_summary(self) -> Dict[str, Any]:
        """Get summary of key metrics"""
        try:
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                # Get counts
                announcements = await conn.fetchval("SELECT COUNT(*) FROM announcement_logs")
                zones = await conn.fetchval("SELECT COUNT(*) FROM zones WHERE is_active = TRUE")
                officers = await conn.fetchval("SELECT COUNT(*) FROM passkeys WHERE is_active = TRUE")
                
                # Get today's announcements
                today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
                today_count = await conn.fetchval(
                    "SELECT COUNT(*) FROM announcement_logs WHERE created_at >= $1",
                    today_start
                )
                
                return {
                    'total_announcements': announcements,
                    'today_announcements': today_count,
                    'active_zones': zones,
                    'active_officers': officers,
                    'timestamp': time.time(),
                }
        except Exception as e:
            return {
                'total_announcements': 0,
                'today_announcements': 0,
                'active_zones': 0,
                'active_officers': 0,
                'error': str(e),
            }
    
    async def get_storage_with_alerts(self) -> Dict[str, Any]:
        """Get storage status with active alerts for dashboard"""
        try:
            from .monitoring.storage_alerts import get_storage_monitor, get_storage_status
            
            # Get current storage status
            status = await get_storage_status()
            monitor = get_storage_monitor()
            
            # Get recent unacknowledged alerts
            alerts = [
                {
                    "id": alert.id,
                    "type": alert.alert_type.value,
                    "severity": alert.severity.name,
                    "message": alert.message,
                    "recommended_action": alert.recommended_action,
                    "timestamp": alert.timestamp.isoformat(),
                    "disk_usage_percent": alert.metrics.disk_usage_percent,
                    "audio_gb": alert.metrics.audio_gb,
                }
                for alert in monitor.get_alert_history(10)
                if not alert.acknowledged
            ]
            
            # Add warning banner if threshold reached
            warning_banner = None
            if status["disk"]["usage_percent"] >= 75:
                warning_banner = {
                    "type": "storage_warning",
                    "severity": "critical" if status["disk"]["usage_percent"] >= 95 else 
                               "warning" if status["disk"]["usage_percent"] >= 85 else "caution",
                    "title": "Storage Alert",
                    "message": f"Disk usage at {status['disk']['usage_percent']:.1f}% - Cleanup recommended",
                    "action": {
                        "label": "View Cleanup Options",
                        "endpoint": "/api/storage/cleanup",
                    }
                }
            
            return {
                "status": status["disk"]["status"],
                "disk_usage_percent": status["disk"]["usage_percent"],
                "free_gb": status["disk"]["free_gb"],
                "audio_storage_gb": status["audio"]["audio_gb"],
                "recording_count": status["audio"]["recording_count"],
                "thresholds": status["thresholds"],
                "alerts": alerts,
                "warning_banner": warning_banner,
            }
        except Exception as e:
            return {
                "status": "unknown",
                "error": str(e),
                "alerts": [],
                "warning_banner": None,
            }


# Service instance
monitoring_service = DashboardMonitoringService()


@router.get("/health")
async def get_dashboard_health():
    """Get comprehensive health data for dashboard"""
    global_health = await monitoring_service.get_global_health()
    infrastructure = await monitoring_service.get_infrastructure_nodes()
    metrics_summary = await monitoring_service.get_metrics_summary()
    recent_logs = await monitoring_service.get_recent_logs(limit=20)
    
    # Get storage status and alerts
    storage_data = await monitoring_service.get_storage_with_alerts()
    
    return {
        "status": "success",
        "data": {
            "global": global_health,
            "infrastructure": infrastructure,
            "metrics": metrics_summary,
            "recent_logs": recent_logs,
            "storage": storage_data,
        }
    }


@router.get("/health/live")
async def get_live_metrics():
    """Get live metrics for auto-refresh"""
    global_health = await monitoring_service.get_global_health()
    infrastructure = await monitoring_service.get_infrastructure_nodes()
    
    return {
        "status": "success",
        "data": {
            "global": global_health,
            "infrastructure": infrastructure,
            "timestamp": time.time(),
        }
    }


@router.get("/logs")
async def get_logs(limit: int = 50, source: str = None):
    """Get recent system logs with optional source filter
    
    Sources: api, database, freeswitch, call
    """
    logs = await monitoring_service.get_recent_logs(limit=limit, source=source)
    return {
        "status": "success",
        "data": logs,
        "source": source or "all",
    }


@router.get("/metrics/summary")
async def get_metrics_summary():
    """Get metrics summary"""
    metrics = await monitoring_service.get_metrics_summary()
    return {
        "status": "success",
        "data": metrics,
    }


@router.get("/debug/api-logs")
async def debug_api_logs():
    """Debug endpoint to check API logs"""
    global _api_logs
    return {
        "status": "success",
        "count": len(_api_logs),
        "logs": list(_api_logs)[-10:],  # Last 10 logs
    }


# WebSocket for real-time log streaming
class LogConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self._running = False
        self._task = None
    
    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        
        # Start background task if not running
        if not self._running:
            self._running = True
            self._task = asyncio.create_task(self._broadcast_logs())
    
    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        
        # Stop background task if no connections
        if not self.active_connections and self._task:
            self._task.cancel()
            self._running = False
    
    async def _broadcast_logs(self):
        """Broadcast new logs to all connected clients"""
        global _api_log_id, _freeswitch_log_id, _call_log_id, _alert_log_id
        last_db_check = datetime.utcnow()
        last_api_log_id = _api_log_id
        last_fs_log_id = _freeswitch_log_id
        last_call_log_id = _call_log_id
        last_alert_log_id = _alert_log_id
        
        while self._running:
            try:
                await asyncio.sleep(2)  # Check every 2 seconds
                
                if not self.active_connections:
                    continue
                
                # Check for new database logs (announcements)
                try:
                    pool = await get_db_pool()
                    async with pool.acquire() as conn:
                        rows = await conn.fetch(
                            """
                            SELECT 
                                al.id,
                                al.call_uuid,
                                al.status,
                                al.created_at,
                                pk.name as officer_name,
                                z.zone_name
                            FROM announcement_logs al
                            LEFT JOIN passkeys pk ON al.passkey_id = pk.id
                            LEFT JOIN zones z ON al.zone_id = z.id
                            WHERE al.created_at > $1
                            ORDER BY al.created_at ASC
                            """,
                            last_db_check
                        )
                        
                        for row in rows:
                            timestamp = row['created_at']
                            timestamp_str = _iso_utc(timestamp)
                            
                            if row['status'] == 'error':
                                level = 'ERROR'
                            elif row['status'] == 'pending':
                                level = 'WARN'
                            else:
                                level = 'INFO'
                            
                            log_entry = {
                                'id': f"db_{row['id']}",
                                'timestamp': timestamp_str,
                                'level': level,
                                'message': f"Announcement {row['status']} | Zone: {row['zone_name'] or 'N/A'} | Officer: {row['officer_name'] or 'Unknown'}",
                                'type': 'new_log',
                                'source': 'database',
                            }
                            
                            await self._broadcast_log(log_entry)
                            
                            # Also add to call logs for IVR tracking
                            add_call_log(
                                message=f"Call {row['status']} | Zone: {row['zone_name'] or 'N/A'}",
                                level=level,
                                call_uuid=row['call_uuid'],
                                zone=row['zone_name'],
                                status=row['status']
                            )
                            
                            last_db_check = row['created_at']
                
                except Exception as e:
                    print(f"Error broadcasting DB logs: {e}")
                
                # Check for new API logs
                try:
                    global _api_logs
                    current_api_id = _api_log_id
                    
                    if current_api_id > last_api_log_id:
                        new_api_logs = [log for log in _api_logs if int(log['id'].split('_')[1]) > last_api_log_id]
                        
                        for log in new_api_logs:
                            timestamp = log['timestamp']
                            timestamp_str = _iso_utc(timestamp)
                            
                            log_entry = {
                                'id': log['id'],
                                'timestamp': timestamp_str,
                                'level': log['level'],
                                'message': log['message'],
                                'type': 'new_log',
                                'source': 'api',
                            }
                            
                            await self._broadcast_log(log_entry)
                        
                        last_api_log_id = current_api_id
                
                except Exception as e:
                    print(f"Error broadcasting API logs: {e}")
                
                # Check for new FreeSWITCH logs
                try:
                    global _freeswitch_logs
                    current_fs_id = _freeswitch_log_id
                    
                    if current_fs_id > last_fs_log_id:
                        new_fs_logs = [log for log in _freeswitch_logs if int(log['id'].split('_')[1]) > last_fs_log_id]
                        
                        for log in new_fs_logs:
                            timestamp = log['timestamp']
                            timestamp_str = _iso_utc(timestamp)
                            
                            log_entry = {
                                'id': log['id'],
                                'timestamp': timestamp_str,
                                'level': log['level'],
                                'message': log['message'],
                                'type': 'new_log',
                                'source': 'freeswitch',
                                'call_uuid': log.get('call_uuid'),
                            }
                            
                            await self._broadcast_log(log_entry)
                        
                        last_fs_log_id = current_fs_id
                
                except Exception as e:
                    print(f"Error broadcasting FreeSWITCH logs: {e}")
                
                # Check for new Call logs
                try:
                    global _call_logs
                    current_call_id = _call_log_id
                    
                    if current_call_id > last_call_log_id:
                        new_call_logs = [log for log in _call_logs if int(log['id'].split('_')[1]) > last_call_log_id]
                        
                        for log in new_call_logs:
                            timestamp = log['timestamp']
                            timestamp_str = _iso_utc(timestamp)
                            
                            log_entry = {
                                'id': log['id'],
                                'timestamp': timestamp_str,
                                'level': log['level'],
                                'message': log['message'],
                                'type': 'new_log',
                                'source': 'call',
                                'call_uuid': log.get('call_uuid'),
                            }
                            
                            await self._broadcast_log(log_entry)
                        
                        last_call_log_id = current_call_id

                except Exception as e:
                    print(f"Error broadcasting Call logs: {e}")

                # Check for new triggered alerts
                try:
                    global _alert_logs
                    current_alert_id = _alert_log_id

                    if current_alert_id > last_alert_log_id:
                        new_alert_logs = [log for log in _alert_logs if int(log['id'].split('_')[1]) > last_alert_log_id]

                        for log in new_alert_logs:
                            timestamp = log['timestamp']
                            timestamp_str = _iso_utc(timestamp)

                            log_entry = {
                                'id': log['id'],
                                'timestamp': timestamp_str,
                                'level': log['level'],
                                'message': log['message'],
                                'type': 'new_log',
                                'source': 'alert',
                                'severity': log.get('severity'),
                                'category': log.get('category'),
                            }

                            await self._broadcast_log(log_entry)

                        last_alert_log_id = current_alert_id

                except Exception as e:
                    print(f"Error broadcasting alert logs: {e}")

            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Log broadcast error: {e}")
                await asyncio.sleep(5)
    
    async def _broadcast_log(self, log_entry: dict):
        """Broadcast a single log entry to all connected clients"""
        dead_connections = []
        for connection in self.active_connections:
            try:
                await connection.send_json(log_entry)
            except:
                dead_connections.append(connection)
        
        # Remove dead connections
        for conn in dead_connections:
            if conn in self.active_connections:
                self.active_connections.remove(conn)


log_manager = LogConnectionManager()


@router.websocket("/logs/ws")
async def websocket_logs(websocket: WebSocket):
    """WebSocket endpoint for real-time log streaming"""
    await log_manager.connect(websocket)
    try:
        while True:
            # Wait for client messages with a timeout
            # This keeps the connection alive while allowing clean disconnect
            try:
                data = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=30.0  # 30 second timeout
                )
                # Handle client commands if needed
                if data == "ping":
                    await websocket.send_text("pong")
            except asyncio.TimeoutError:
                # Send a keepalive ping
                try:
                    await websocket.send_json({"type": "keepalive"})
                except:
                    # If send fails, connection is dead
                    break
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"WebSocket error: {e}")
    finally:
        log_manager.disconnect(websocket)
