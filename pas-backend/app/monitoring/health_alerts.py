"""
Health-Based Alerting System

Monitors system health and automatically sends SNMP alerts when services fail.
Integrates with the health checker and SNMP alert manager.
"""

import asyncio
import time
from typing import Dict, Set, Optional
from datetime import datetime

from .health import HealthChecker, HealthStatus, ComponentHealth, SystemHealth
from .snmp_alerts import (
    get_alert_manager,
    send_snmp_trap,
    Alert,
    AlertSeverity,
    AlertCategory,
)


class HealthAlertMonitor:
    """
    Monitors health status and sends alerts for service failures
    
    Features:
    - Tracks service state transitions (healthy -> unhealthy)
    - Sends SNMP traps when services go down
    - Sends cleared notifications when services recover
    - Prevents alert spam with deduplication
    """
    
    # Service to category mapping
    SERVICE_CATEGORIES = {
        'database': AlertCategory.DATABASE,
        'redis': AlertCategory.SYSTEM,
        'disk': AlertCategory.PERFORMANCE,
        'memory': AlertCategory.PERFORMANCE,
        'freeswitch': AlertCategory.TELEPHONY,
        'ivr': AlertCategory.TELEPHONY,
        'api': AlertCategory.AVAILABILITY,
    }
    
    def __init__(self, check_interval_seconds: int = 30):
        self.check_interval = check_interval_seconds
        self.health_checker = HealthChecker()
        self._monitoring_task: Optional[asyncio.Task] = None
        self._running = False
        
        # Track service states
        self._service_states: Dict[str, HealthStatus] = {}
        self._alert_sent: Set[str] = set()  # Track which alerts have been sent
        
    async def start_monitoring(self):
        """Start the health alert monitoring loop"""
        if self._running:
            return
            
        self._running = True
        self._monitoring_task = asyncio.create_task(self._monitor_loop())
        print("[HealthAlerts] Started health-based alert monitoring")
        
    async def stop_monitoring(self):
        """Stop the monitoring loop"""
        self._running = False
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
        print("[HealthAlerts] Stopped health-based alert monitoring")
        
    async def _monitor_loop(self):
        """Main monitoring loop"""
        while self._running:
            try:
                await self._check_health()
                await asyncio.sleep(self.check_interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[HealthAlerts] Monitor error: {e}")
                await asyncio.sleep(self.check_interval)
    
    async def _check_health(self):
        """Check health and send alerts for state changes"""
        try:
            health = await self.health_checker.check_all()
            
            # Record uptime stats in background
            asyncio.create_task(self._record_uptime_stats(health.components))
            
            for component in health.components:
                await self._process_component(component)
                
        except Exception as e:
            print(f"[HealthAlerts] Health check failed: {e}")
            
    async def _record_uptime_stats(self, components):
        """Record the check results in the daily uptime table"""
        try:
            import psycopg2
            from app.config import DB_CONFIG
            from datetime import date
            from .health import HealthStatus
            
            today = date.today()
            
            conn = psycopg2.connect(**DB_CONFIG)
            conn.autocommit = True
            cursor = conn.cursor()
            
            for comp in components:
                # Add 'api' as a component if it's the health loop itself running
                up_inc = 1 if comp.status == HealthStatus.HEALTHY else 0
                degraded_inc = 1 if comp.status == HealthStatus.DEGRADED else 0
                down_inc = 1 if comp.status == HealthStatus.UNHEALTHY else 0
                
                cursor.execute("""
                    INSERT INTO service_uptime_daily (date, service_name, up_checks, down_checks, degraded_checks)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (date, service_name) 
                    DO UPDATE SET 
                        up_checks = service_uptime_daily.up_checks + EXCLUDED.up_checks,
                        down_checks = service_uptime_daily.down_checks + EXCLUDED.down_checks,
                        degraded_checks = service_uptime_daily.degraded_checks + EXCLUDED.degraded_checks
                """, (today, comp.name, up_inc, down_inc, degraded_inc))
            
            # Also explicitly log 'api' since the monitor itself is running
            cursor.execute("""
                INSERT INTO service_uptime_daily (date, service_name, up_checks, down_checks, degraded_checks)
                VALUES (%s, 'api', 1, 0, 0)
                ON CONFLICT (date, service_name) 
                DO UPDATE SET up_checks = service_uptime_daily.up_checks + 1
            """, (today,))
            
            cursor.close()
            conn.close()
        except Exception as e:
            print(f"[HealthAlerts] Failed to record uptime: {e}")
            
    async def _process_component(self, component: ComponentHealth):
        """Process a single component's health status"""
        service_name = component.name
        current_status = component.status
        previous_status = self._service_states.get(service_name)
        
        # Skip if no state change
        if previous_status == current_status:
            return
        
        # Update state tracking
        self._service_states[service_name] = current_status
        
        # Determine if alert should be sent
        alert_key = f"{service_name}_down"
        
        if current_status == HealthStatus.UNHEALTHY:
            # Service went down - send alert
            await self._send_service_alert(
                service_name,
                AlertSeverity.CRITICAL,
                f"Service {service_name} is DOWN: {component.message}",
                component
            )
            self._alert_sent.add(alert_key)
            
        elif current_status == HealthStatus.DEGRADED:
            # Service degraded - send warning
            await self._send_service_alert(
                service_name,
                AlertSeverity.MAJOR,
                f"Service {service_name} is DEGRADED: {component.message}",
                component
            )
            
        elif current_status == HealthStatus.HEALTHY and alert_key in self._alert_sent:
            # Service recovered - send cleared
            await self._send_service_alert(
                service_name,
                AlertSeverity.CLEARED,
                f"Service {service_name} is now HEALTHY",
                component
            )
            self._alert_sent.discard(alert_key)
    
    async def _send_service_alert(
        self,
        service_name: str,
        severity: AlertSeverity,
        message: str,
        component: ComponentHealth
    ):
        """Send an SNMP and Email alert for a service"""
        try:
            category = self.SERVICE_CATEGORIES.get(service_name, AlertCategory.SYSTEM)
            
            alert = Alert(
                name=f"SERVICE_{severity.name}_{service_name.upper()}",
                severity=severity,
                category=category,
                message=message,
                source=f"pas-{service_name}",
                details={
                    "service": service_name,
                    "response_time_ms": round(component.response_time_ms, 2),
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )
            
            # SNMP is the alert channel (email was removed per the client's requirement).
            # Only send when the admin has enabled SNMP and configured an NMS/trap
            # receiver in Settings. With no receiver configured (e.g. before the site's
            # NMS exists) the alert is recorded locally but not sent anywhere — there is
            # nowhere to send it, and firing traps at an unconfigured/default host would
            # just produce noise and errors.
            from ..settings_store import get_all as get_all_settings
            try:
                s = get_all_settings()
            except Exception as e:
                print(f"[HealthAlerts] settings lookup failed: {e}")
                s = {}

            if str(s.get("snmp_enabled", "false")).lower() == "true" and s.get("snmp_nms_host"):
                # Rebuild the manager from the dashboard settings on every send. The old
                # code used a no-arg singleton whose version defaulted to v3 while
                # send_alert only overrode host/port — so the dashboard's v2c/community
                # choice was ignored and traps went out as v3, which a v2c NMS rejects.
                from .snmp_alerts import init_alert_manager
                try:
                    mgr = init_alert_manager(
                        nms_host=s.get("snmp_nms_host"),
                        nms_port=int(s.get("snmp_nms_port") or 162),
                        snmp_version=(s.get("snmp_version") or "v2c"),
                        community=(s.get("snmp_community") or "public"),
                    )
                    ok = await mgr.send_alert(alert)
                    print(f"[HealthAlerts] SNMP {severity.name} alert for {service_name}: "
                          f"{'sent to ' + s.get('snmp_nms_host') if ok else 'SEND FAILED'}")
                except Exception as e:
                    print(f"[HealthAlerts] SNMP send error for {service_name}: {e}")
            else:
                print(f"[HealthAlerts] {severity.name} alert for {service_name} recorded "
                      f"(SNMP not configured — set an NMS in Settings to send traps)")

        except Exception as e:
            print(f"[HealthAlerts] Error processing alert for {service_name}: {e}")
    
    async def check_now(self) -> Dict[str, any]:
        """Trigger immediate health check and return results"""
        await self._check_health()
        return {
            "service_states": {k: v.value for k, v in self._service_states.items()},
            "active_alerts": list(self._alert_sent),
        }


# Global instance
_health_alert_monitor: Optional[HealthAlertMonitor] = None


def get_health_alert_monitor() -> HealthAlertMonitor:
    """Get or create global health alert monitor"""
    global _health_alert_monitor
    if _health_alert_monitor is None:
        _health_alert_monitor = HealthAlertMonitor()
    return _health_alert_monitor


async def start_health_monitoring():
    """Start the health alert monitoring"""
    monitor = get_health_alert_monitor()
    await monitor.start_monitoring()


async def stop_health_monitoring():
    """Stop the health alert monitoring"""
    monitor = get_health_alert_monitor()
    await monitor.stop_monitoring()


async def check_health_now():
    """Trigger immediate health check with alerts"""
    monitor = get_health_alert_monitor()
    return await monitor.check_now()
