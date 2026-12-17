"""
Monitoring API Routes

Provides endpoints for:
- /metrics - Prometheus metrics
- /health - Health checks
- /ready - Readiness probe
- /live - Liveness probe
- /api/alerts/webhook - Alert webhook receiver
- /api/alerts/snmp - SNMP alert handler
"""

from fastapi import APIRouter, HTTPException, Request, BackgroundTasks
from fastapi.responses import PlainTextResponse, JSONResponse
from typing import Dict, Any, List
import time
import os

from .metrics import generate_metrics, get_metrics_registry
from .health import HealthChecker, SystemHealth, HealthStatus, to_dict
from .snmp_alerts import (
    get_alert_manager, 
    send_snmp_trap, 
    AlertSeverity, 
    AlertCategory,
    Alert,
    SNMP_MOCK_MODE,
)
from .health_alerts import (
    get_health_alert_monitor,
    start_health_monitoring,
    stop_health_monitoring,
    check_health_now,
)
from .logger import get_logger

router = APIRouter(tags=["Monitoring"])
logger = get_logger('pas.monitoring')

# Initialize health checker
health_checker = HealthChecker()


@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics():
    """
    Prometheus metrics endpoint
    Returns all collected metrics in Prometheus format
    """
    return PlainTextResponse(
        content=generate_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8"
    )


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """
    Comprehensive health check endpoint
    Checks all system components and returns detailed status
    """
    try:
        health = await health_checker.check_all()
        status_code = 200 if health.status == HealthStatus.HEALTHY else 503
        
        return JSONResponse(
            content=to_dict(health),
            status_code=status_code,
        )
    except Exception as e:
        logger.error("Health check failed", extra={"error": str(e)})
        return JSONResponse(
            content={
                "status": "unhealthy",
                "error": str(e),
                "timestamp": time.time(),
            },
            status_code=503,
        )


@router.get("/ready")
async def readiness_check() -> Dict[str, str]:
    """
    Kubernetes readiness probe endpoint
    Returns 200 when the application is ready to receive traffic
    """
    try:
        # Check critical dependencies
        health = await health_checker.check_all()
        
        # Consider ready if database is accessible
        db_health = next(
            (c for c in health.components if c.name == "database"),
            None
        )
        
        if db_health and db_health.status == HealthStatus.HEALTHY:
            return {"status": "ready"}
        else:
            raise HTTPException(
                status_code=503,
                detail="Database not available"
            )
            
    except Exception as e:
        raise HTTPException(
            status_code=503,
            detail=f"Not ready: {str(e)}"
        )


@router.get("/live")
async def liveness_check() -> Dict[str, str]:
    """
    Kubernetes liveness probe endpoint
    Returns 200 if the application is running
    """
    return {"status": "alive"}


@router.get("/api/health/detailed")
async def detailed_health() -> Dict[str, Any]:
    """
    Detailed health check with component breakdown
    """
    health = await health_checker.check_all()
    
    # Categorize components
    categories = {
        "databases": [],
        "caches": [],
        "storage": [],
        "system": [],
        "custom": [],
    }
    
    for component in health.components:
        if component.name in ["database"]:
            categories["databases"].append(component)
        elif component.name in ["redis"]:
            categories["caches"].append(component)
        elif component.name in ["disk", "memory"]:
            categories["system"].append(component)
        else:
            categories["custom"].append(component)
    
    return {
        "status": health.status.value,
        "summary": {
            "total": len(health.components),
            "healthy": sum(1 for c in health.components if c.status == HealthStatus.HEALTHY),
            "degraded": sum(1 for c in health.components if c.status == HealthStatus.DEGRADED),
            "unhealthy": sum(1 for c in health.components if c.status == HealthStatus.UNHEALTHY),
        },
        "categories": {
            cat: [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "response_time_ms": round(c.response_time_ms, 2),
                    "message": c.message,
                }
                for c in comps
            ]
            for cat, comps in categories.items()
        },
        "timestamp": health.timestamp,
        "version": health.version,
    }


# ==========================================
# Alert Handling Routes
# ==========================================

@router.post("/api/alerts/webhook")
async def alert_webhook(request: Request, background_tasks: BackgroundTasks):
    """
    Receive alerts from Alertmanager via webhook
    Processes internal alerting and logging
    """
    try:
        payload = await request.json()
        
        alerts = payload.get('alerts', [])
        group_labels = payload.get('groupLabels', {})
        common_labels = payload.get('commonLabels', {})
        
        logger.info(
            "Received alerts from Alertmanager",
            extra={
                "alert_count": len(alerts),
                "group": group_labels.get('alertname'),
                "severity": common_labels.get('severity'),
            }
        )
        
        for alert in alerts:
            status = alert.get('status')  # 'firing' or 'resolved'
            labels = alert.get('labels', {})
            annotations = alert.get('annotations', {})
            
            alert_name = labels.get('alertname', 'UNKNOWN')
            severity = labels.get('severity', 'warning')
            service = labels.get('service', 'unknown')
            summary = annotations.get('summary', 'No summary')
            description = annotations.get('description', 'No description')
            
            # Log the alert
            if status == 'firing':
                logger.warning(
                    f"Alert firing: {alert_name}",
                    extra={
                        "alert_name": alert_name,
                        "severity": severity,
                        "service": service,
                        "summary": summary,
                        "description": description,
                    }
                )
            else:
                logger.info(
                    f"Alert resolved: {alert_name}",
                    extra={"alert_name": alert_name}
                )
        
        return {"status": "received", "count": len(alerts)}
        
    except Exception as e:
        logger.error(f"Failed to process alert webhook: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/alerts/snmp")
async def snmp_alert_handler(request: Request, background_tasks: BackgroundTasks):
    """
    Handle SNMP trap generation for critical alerts
    This endpoint is called by Alertmanager for SNMP notification
    """
    try:
        payload = await request.json()
        alerts = payload.get('alerts', [])
        
        # Get severity from header
        severity_header = request.headers.get('X-Alert-Severity', 'warning')
        
        manager = get_alert_manager()
        sent_count = 0
        
        for alert_data in alerts:
            labels = alert_data.get('labels', {})
            annotations = alert_data.get('annotations', {})
            
            alert_name = labels.get('alertname', 'UNKNOWN_ALERT')
            severity = labels.get('severity', severity_header)
            service = labels.get('service', 'unknown')
            summary = annotations.get('summary', '')
            description = annotations.get('description', '')
            
            # Create and send SNMP trap
            alert = Alert(
                name=alert_name,
                severity=AlertSeverity[severity.upper()],
                category=AlertCategory.SYSTEM,
                message=f"{summary}: {description}",
                source=service,
                details={
                    "status": alert_data.get('status'),
                    "starts_at": alert_data.get('startsAt'),
                    "generator_url": alert_data.get('generatorURL'),
                }
            )
            
            # Send in background to not block response
            background_tasks.add_task(manager.send_alert, alert)
            sent_count += 1
        
        return {
            "status": "processing",
            "snmp_traps_queued": sent_count,
        }
        
    except Exception as e:
        logger.error(f"Failed to process SNMP alert: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/alerts/test")
async def test_alert(
    severity: str = "warning",
    message: str = "Test alert from PAS Engine",
):
    """
    Send a test SNMP alert
    Useful for verifying NMS integration
    """
    try:
        success = await send_snmp_trap(
            name="TEST_ALERT",
            severity=severity,
            message=message,
            category="system",
            source="pas-test",
            details={"test": True, "timestamp": time.time()},
        )
        
        if success:
            return {"status": "sent", "message": "Test alert sent successfully"}
        else:
            raise HTTPException(status_code=500, detail="Failed to send SNMP trap")
            
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/monitoring/uptime-history")
async def get_uptime_history(days: int = 90) -> Dict[str, Any]:
    """
    Get real historical uptime data for all services from the database
    """
    import psycopg2
    from app.config import DB_CONFIG
    from datetime import date, timedelta
    
    end_date = date.today()
    start_date = end_date - timedelta(days=days - 1)
    
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT date, service_name, up_checks, down_checks, degraded_checks
            FROM service_uptime_daily
            WHERE date >= %s AND date <= %s
            ORDER BY date ASC
        """, (start_date, end_date))
        
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        
        # Format the data
        history_map = {}
        for row in rows:
            record_date = row[0].isoformat()
            service = row[1]
            up = row[2]
            down = row[3]
            degraded = row[4]
            
            total = up + down + degraded
            
            status = 'unknown'
            if total > 0:
                if down > 0:
                    status = 'down'
                elif degraded > 0:
                    status = 'degraded'
                else:
                    status = 'up'
                    
            if service not in history_map:
                history_map[service] = {}
                
            history_map[service][record_date] = status
            
        return {
            "status": "success",
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "data": history_map
        }
    except Exception as e:
        return {"status": "error", "message": str(e), "data": {}}


@router.get("/api/alerts/history")
async def get_alert_history(limit: int = 100) -> List[Dict[str, Any]]:
    """
    Get recent alert history
    """
    manager = get_alert_manager()
    history = manager.get_alert_history(limit)
    
    return [
        {
            "alert_id": alert.alert_id,
            "name": alert.name,
            "severity": alert.severity.name,
            "category": alert.category.value,
            "message": alert.message,
            "source": alert.source,
            "timestamp": alert.timestamp,
            "details": alert.details,
        }
        for alert in history
    ]


@router.delete("/api/alerts/history")
async def clear_alert_history():
    """
    Clear alert history
    """
    manager = get_alert_manager()
    manager.clear_history()
    return {"status": "cleared"}


# ==========================================
# Metrics Exploration Routes
# ==========================================

@router.get("/api/metrics/summary")
async def metrics_summary() -> Dict[str, Any]:
    """
    Get a summary of current metrics
    """
    from .metrics import (
        pas_announcements_total,
        pas_ivr_calls_total,
        pas_tts_requests_total,
    )
    
    return {
        "announcements": {
            "total": sum(pas_announcements_total._value.values()),
        },
        "ivr_calls": {
            "total": sum(pas_ivr_calls_total._value.values()),
        },
        "tts_requests": {
            "total": sum(pas_tts_requests_total._value.values()),
        },
        "timestamp": time.time(),
    }


# ==========================================
# Storage Monitoring Routes
# ==========================================

@router.get("/api/storage/status")
async def storage_status() -> Dict[str, Any]:
    """
    Get current storage status including disk and recorded-audio usage
    Shows warning at 75% threshold
    """
    from .storage_alerts import get_storage_status
    return await get_storage_status()


@router.post("/api/storage/check")
async def storage_check() -> Dict[str, Any]:
    """
    Trigger immediate storage check and return alert if threshold exceeded
    """
    from .storage_alerts import check_storage_now
    alert = await check_storage_now()
    
    if alert:
        return {
            "status": "alert_triggered",
            "alert": {
                "id": alert.id,
                "type": alert.alert_type.value,
                "severity": alert.severity.name,
                "message": alert.message,
                "recommended_action": alert.recommended_action,
                "timestamp": alert.timestamp.isoformat(),
            },
            "metrics": {
                "disk_usage_percent": alert.metrics.disk_usage_percent,
                "disk_free_gb": alert.metrics.disk_free_gb,
                "audio_gb": alert.metrics.audio_gb,
                "recording_count": alert.metrics.recording_count,
            }
        }
    
    from .storage_alerts import get_storage_status
    status = await get_storage_status()
    return {
        "status": "healthy",
        "message": "Storage usage within normal limits",
        "storage": status,
    }


@router.get("/api/storage/alerts")
async def storage_alert_history(limit: int = 50) -> List[Dict[str, Any]]:
    """
    Get storage alert history
    """
    from .storage_alerts import get_storage_monitor
    monitor = get_storage_monitor()
    alerts = monitor.get_alert_history(limit)
    
    return [
        {
            "id": alert.id,
            "type": alert.alert_type.value,
            "severity": alert.severity.name,
            "message": alert.message,
            "recommended_action": alert.recommended_action,
            "timestamp": alert.timestamp.isoformat(),
            "disk_usage_percent": alert.metrics.disk_usage_percent,
            "audio_gb": alert.metrics.audio_gb,
            "acknowledged": alert.acknowledged,
        }
        for alert in alerts
    ]


@router.post("/api/storage/cleanup")
async def storage_cleanup(
    recording_days: int = 30,
    tts_days: int = 7,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """
    Cleanup old audio files from storage
    
    Args:
        recording_days: Delete recordings older than this many days
        tts_days: Delete TTS cache older than this many days
        dry_run: If True, only report what would be deleted
    """
    from .storage_alerts import get_storage_monitor
    monitor = get_storage_monitor()
    
    result = await monitor.cleanup_old_files(
        recording_days=recording_days,
        tts_days=tts_days,
        dry_run=dry_run,
    )
    
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    
    return result


@router.post("/api/storage/cleanup/execute")
async def execute_storage_cleanup(
    recording_days: int = 30,
    tts_days: int = 7,
) -> Dict[str, Any]:
    """
    Execute cleanup of old audio files (non-dry-run)
    Requires confirmation - this will permanently delete files
    """
    from .storage_alerts import get_storage_monitor
    monitor = get_storage_monitor()
    
    result = await monitor.cleanup_old_files(
        recording_days=recording_days,
        tts_days=tts_days,
        dry_run=False,
    )
    
    if "error" in result:
        raise HTTPException(status_code=500, detail=result["error"])
    
    return {
        "status": "cleanup_completed",
        **result,
    }


# ==========================================
# Health Alert Monitoring Routes
# ==========================================

@router.post("/api/alerts/health/start")
async def start_health_alerts():
    """
    Start automatic health-based SNMP alerting
    Monitors services and sends SNMP traps on failures
    """
    await start_health_monitoring()
    return {
        "status": "started",
        "message": "Health-based alert monitoring started",
        "check_interval_seconds": 30,
    }


@router.post("/api/alerts/health/stop")
async def stop_health_alerts():
    """
    Stop automatic health-based SNMP alerting
    """
    await stop_health_monitoring()
    return {
        "status": "stopped",
        "message": "Health-based alert monitoring stopped",
    }


@router.get("/api/alerts/health/status")
async def health_alert_status():
    """
    Get current health alert monitor status
    """
    monitor = get_health_alert_monitor()
    return {
        "running": monitor._running,
        "service_states": {k: v.value for k, v in monitor._service_states.items()},
        "active_alerts": list(monitor._alert_sent),
        "check_interval_seconds": monitor.check_interval,
    }


@router.post("/api/alerts/health/check-now")
async def trigger_health_check():
    """
    Trigger immediate health check with alerts
    """
    result = await check_health_now()
    return {
        "status": "checked",
        **result,
    }


@router.post("/api/alerts/test-service-down")
async def test_service_down_alert(
    service: str = "test-service",
    severity: str = "critical",
):
    """
    Test alert by simulating a service failure
    """
    severity_enum = AlertSeverity[severity.upper()]
    
    success = await send_snmp_trap(
        name=f"SERVICE_{severity.upper()}_{service.upper()}",
        severity=severity,
        message=f"Test: Service {service} is {severity}",
        category="availability",
        source=f"pas-{service}",
        details={
            "test": True,
            "service": service,
            "simulated": True,
            "timestamp": time.time(),
        }
    )
    
    return {
        "status": "sent" if success else "failed",
        "service": service,
        "severity": severity,
        "snmp_mode": "MOCK" if SNMP_MOCK_MODE else "REAL",
        "message": f"Test alert for {service} sent successfully" if success else "Failed to send alert",
    }


@router.get("/api/alerts/snmp-status")
async def snmp_status():
    """
    Get SNMP configuration status
    """
    from .snmp_alerts import _SNMP_AVAILABLE
    
    manager = get_alert_manager()
    
    return {
        "snmp_available": _SNMP_AVAILABLE,
        "mock_mode": SNMP_MOCK_MODE,
        "nms_host": manager.nms_host,
        "nms_port": manager.nms_port,
        "snmp_version": manager.snmp_version,
        "alert_history_count": len(manager.get_alert_history()),
    }


# ==========================================
# Prometheus Proxy Routes
# ==========================================

import httpx

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")

@router.get("/api/metrics/prometheus")
async def prometheus_proxy(
    query: str,
    start: int = None,
    end: int = None,
    step: int = None
) -> Dict[str, Any]:
    """
    Proxy requests to Prometheus API
    Used by dashboard to fetch metrics without direct Prometheus access
    
    If start, end, step are provided, uses query_range endpoint for historical data.
    Otherwise uses instant query endpoint.
    """
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            # Use query_range if time parameters are provided
            if start is not None and end is not None and step is not None:
                response = await client.get(
                    f"{PROMETHEUS_URL}/api/v1/query_range",
                    params={
                        "query": query,
                        "start": start,
                        "end": end,
                        "step": step
                    }
                )
            else:
                # Instant query for current values
                response = await client.get(
                    f"{PROMETHEUS_URL}/api/v1/query",
                    params={"query": query}
                )
            response.raise_for_status()
            return response.json()
    except Exception as e:
        logger.error(f"Failed to proxy Prometheus query: {e}", extra={"query": query})
        raise HTTPException(status_code=503, detail=f"Prometheus unavailable: {str(e)}")
