"""
SNMP v3 Alerting Module for NMS Integration

Sends SNMP traps to enterprise Network Management Systems.
Supports SNMP v3 with authentication and encryption.
Uses pysnmp-lextudio for Python 3.12+ compatibility.
"""

import asyncio
import time
from enum import Enum
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field
from datetime import datetime
import os

# PySNMP imports (pysnmp-lextudio for Python 3.12+ compatibility)
try:
    from pysnmp.hlapi.asyncio import (
        SnmpEngine, CommunityData, UsmUserData,
        UdpTransportTarget, ContextData,
        NotificationType,
        usmHMACSHAAuthProtocol, usmHMACMD5AuthProtocol,
        usmAesCfb128Protocol, usmDESPrivProtocol,
    )
    from pysnmp.smi.rfc1902 import ObjectIdentity
    from pysnmp.proto.rfc1902 import OctetString, Integer32, TimeTicks
    from pysnmp.hlapi.asyncio import sendNotification as send_notification
    _SNMP_AVAILABLE = True
except ImportError as e:
    # SNMP library not available - use mock mode
    _SNMP_AVAILABLE = False
    print(f"[SNMP] WARNING: SNMP library not available ({e}). Running in MOCK mode.")
    # Create dummy classes to prevent crashes
    class DummySnmpEngine:
        pass
    class DummyCommunityData:
        def __init__(self, *args, **kwargs): pass
    class DummyUsmUserData:
        def __init__(self, *args, **kwargs): pass
    SnmpEngine = DummySnmpEngine
    CommunityData = DummyCommunityData
    UsmUserData = DummyUsmUserData

# Mock mode - set to True to simulate SNMP without actual network
# SNMP is the product's alert channel. Default to REALLY sending when the library is
# present; only fall back to mock (log-only) if pysnmp is missing or an operator forces it
# with SNMP_MOCK_MODE=true. health_alerts only calls send_alert once an NMS is configured,
# so "not mock" does not mean "fires traps at nothing".
SNMP_MOCK_MODE = os.getenv('SNMP_MOCK_MODE', 'false').lower() == 'true' or not _SNMP_AVAILABLE


class AlertSeverity(Enum):
    """Alert severity levels matching NMS standards"""
    CRITICAL = 1
    MAJOR = 2
    MINOR = 3
    WARNING = 4
    INFO = 5
    CLEARED = 6


class AlertCategory(Enum):
    """Alert categories for classification"""
    SYSTEM = "system"
    DATABASE = "database"
    NETWORK = "network"
    TELEPHONY = "telephony"
    SECURITY = "security"
    PERFORMANCE = "performance"
    AVAILABILITY = "availability"


@dataclass
class Alert:
    """Alert definition"""
    name: str
    severity: AlertSeverity
    category: AlertCategory
    message: str
    source: str
    timestamp: float = field(default_factory=time.time)
    details: Dict[str, Any] = field(default_factory=dict)
    alert_id: str = field(default_factory=lambda: f"PAS-{int(time.time()*1000)}")


# PAS Enterprise MIB OIDs.
# 1.3.6.1.4.1 is IANA's private-enterprise arc; the number after it is the vendor's
# assigned Private Enterprise Number (PEN). 99999 is a PLACEHOLDER — not a registered
# PEN. Traps still deliver, but the NMS shows them under an unregistered OID with no MIB
# names. For production, set PAS_ENTERPRISE_PEN to Autometers' real IANA-assigned PEN
# (apply free at iana.org/assignments/enterprise-numbers) so the NMS can map the varbinds.
PAS_ENTERPRISE_OID = '1.3.6.1.4.1.' + os.getenv('PAS_ENTERPRISE_PEN', '99999')
SNMP_TRAP_OID = '1.3.6.1.6.3.1.1.4.1.0'

# Alert varbind OIDs
ALERT_OID_ID = f'{PAS_ENTERPRISE_OID}.1.1'
ALERT_OID_SEVERITY = f'{PAS_ENTERPRISE_OID}.1.2'
ALERT_OID_CATEGORY = f'{PAS_ENTERPRISE_OID}.1.3'
ALERT_OID_NAME = f'{PAS_ENTERPRISE_OID}.1.4'
ALERT_OID_MESSAGE = f'{PAS_ENTERPRISE_OID}.1.5'
ALERT_OID_SOURCE = f'{PAS_ENTERPRISE_OID}.1.6'
ALERT_OID_TIMESTAMP = f'{PAS_ENTERPRISE_OID}.1.7'
ALERT_OID_DETAILS = f'{PAS_ENTERPRISE_OID}.1.8'


class SNMPAlertManager:
    """
    SNMP v3 Alert Manager for NMS integration
    
    Features:
    - SNMP v3 with authPriv (authentication + encryption)
    - SNMP v2c community-based (fallback)
    - Configurable via environment variables
    - Alert history with deduplication
    """
    
    def __init__(
        self,
        nms_host: str = None,
        nms_port: int = 162,
        snmp_version: str = 'v3',
        # SNMPv3 parameters
        username: str = None,
        auth_protocol: str = 'SHA',
        auth_password: str = None,
        priv_protocol: str = 'AES',
        priv_password: str = None,
        security_level: str = 'authPriv',
        # SNMPv2c parameters
        community: str = 'public',
    ):
        """
        Initialize SNMP Alert Manager
        
        Environment variables:
        - SNMP_NMS_HOST: NMS server IP/hostname
        - SNMP_NMS_PORT: NMS trap port (default 162)
        - SNMP_VERSION: 'v3' or 'v2c'
        - SNMP_USERNAME: SNMPv3 username
        - SNMP_AUTH_PASSWORD: SNMPv3 auth password
        - SNMP_PRIV_PASSWORD: SNMPv3 encryption password
        - SNMP_COMMUNITY: SNMPv2c community string
        """
        self.nms_host = nms_host or os.getenv('SNMP_NMS_HOST', 'localhost')
        self.nms_port = int(nms_port or os.getenv('SNMP_NMS_PORT', 162))
        self.snmp_version = (snmp_version or os.getenv('SNMP_VERSION', 'v3')).lower()
        
        # SNMPv3 parameters
        self.username = username or os.getenv('SNMP_USERNAME', 'pas_monitor')
        self.auth_protocol = (auth_protocol or os.getenv('SNMP_AUTH_PROTOCOL', 'SHA')).upper()
        self.auth_password = auth_password or os.getenv('SNMP_AUTH_PASSWORD', 'SuperSecret123!')
        self.priv_protocol = (priv_protocol or os.getenv('SNMP_PRIV_PROTOCOL', 'AES')).upper()
        self.priv_password = priv_password or os.getenv('SNMP_PRIV_PASSWORD', 'SuperSecret123!')
        self.security_level = (security_level or os.getenv('SNMP_SECURITY_LEVEL', 'authPriv')).lower()
        
        # SNMPv2c parameters
        self.community = community or os.getenv('SNMP_COMMUNITY', 'public')
        
        # Alert history
        self._alert_history: List[Alert] = []
        self._max_history = 1000
        
        # Check SNMP availability
        if not _SNMP_AVAILABLE:
            print("[SNMP] WARNING: SNMP library not available")
        else:
            print(f"[SNMP] Manager initialized for {self.nms_host}:{self.nms_port} ({self.snmp_version})")
    
    async def send_alert(
        self,
        alert: Alert,
        destination: str = None,
        port: int = None,
    ) -> bool:
        """
        Send an SNMP trap for an alert
        
        Args:
            alert: Alert object to send
            destination: Override NMS host
            port: Override NMS port
            
        Returns:
            True if sent successfully, False otherwise
        """
        # Always add to history for tracking
        self._add_to_history(alert)

        # Mirror every triggered alert into the dashboard's Live System Logs, so
        # operators see alerts in-product even in mock mode / with no NMS. Lazy
        # import (avoids an import cycle) and best-effort (never break alerting).
        try:
            from app.dashboard_monitoring import add_alert_log
            add_alert_log(
                name=alert.name,
                message=alert.message,
                severity_name=alert.severity.name,
                category=getattr(alert.category, 'value', None) or str(getattr(alert, 'category', '')),
                alert_id=alert.alert_id,
            )
        except Exception:
            pass

        # In mock mode, just log and return success
        if SNMP_MOCK_MODE:
            print(f"[SNMP MOCK] Alert: {alert.alert_id} | {alert.name} | {alert.severity.name} | {alert.message}")
            return True
        
        if not _SNMP_AVAILABLE:
            print(f"[SNMP] Would send (no library): {alert.name} - {alert.message}")
            return False
        
        target = destination or self.nms_host
        port = port or self.nms_port
        
        try:
            if self.snmp_version == 'v3':
                return await self._send_v3_trap(alert, target, port)
            else:
                return await self._send_v2c_trap(alert, target, port)
        except Exception as e:
            print(f"[SNMP] Failed to send trap: {e}")
            return False
    
    async def _send_v3_trap(self, alert: Alert, target: str, port: int) -> bool:
        """Send SNMPv3 notification with authentication and encryption"""
        # Map protocol names to pysnmp constants
        auth_proto_map = {
            'MD5': usmHMACMD5AuthProtocol,
            'SHA': usmHMACSHAAuthProtocol,
        }
        priv_proto_map = {
            'AES': usmAesCfb128Protocol,
            'DES': usmDESPrivProtocol,
        }
        
        auth_protocol = auth_proto_map.get(self.auth_protocol, usmHMACSHAAuthProtocol)
        priv_protocol = priv_proto_map.get(self.priv_protocol, usmAesCfb128Protocol)
        
        # Build USM data based on security level
        if self.security_level == 'authPriv':
            usm_data = UsmUserData(
                self.username,
                self.auth_password,
                self.priv_password,
                authProtocol=auth_protocol,
                privProtocol=priv_protocol,
            )
        elif self.security_level == 'authNoPriv':
            usm_data = UsmUserData(
                self.username,
                self.auth_password,
                authProtocol=auth_protocol,
            )
        else:  # noAuthNoPriv
            usm_data = UsmUserData(self.username)
        
        # Build and send notification
        snmp_engine = SnmpEngine()
        
        try:
            error_indication, error_status, error_index, var_binds = await send_notification(
                snmp_engine,
                usm_data,
                UdpTransportTarget((target, port)),
                ContextData(),
                'trap',
                NotificationType(
                    ObjectIdentity(PAS_ENTERPRISE_OID)
                ).addVarBinds(
                    (ObjectIdentity(ALERT_OID_ID), OctetString(alert.alert_id)),
                    (ObjectIdentity(ALERT_OID_SEVERITY), Integer32(alert.severity.value)),
                    (ObjectIdentity(ALERT_OID_CATEGORY), OctetString(alert.category.value)),
                    (ObjectIdentity(ALERT_OID_NAME), OctetString(alert.name)),
                    (ObjectIdentity(ALERT_OID_MESSAGE), OctetString(alert.message)),
                    (ObjectIdentity(ALERT_OID_SOURCE), OctetString(alert.source)),
                    (ObjectIdentity(ALERT_OID_TIMESTAMP), OctetString(str(alert.timestamp))),
                    (ObjectIdentity(ALERT_OID_DETAILS), OctetString(str(alert.details))),
                )
            )
            
            if error_indication:
                print(f"[SNMP v3] Notification failed: {error_indication}")
                return False
            
            self._add_to_history(alert)
            print(f"[SNMP v3] Alert sent: {alert.alert_id} - {alert.name}")
            return True
            
        finally:
            snmp_engine.transportDispatcher.closeDispatcher()
    
    async def _send_v2c_trap(self, alert: Alert, target: str, port: int) -> bool:
        """Send SNMPv2c notification"""
        snmp_engine = SnmpEngine()
        
        try:
            error_indication, error_status, error_index, var_binds = await send_notification(
                snmp_engine,
                CommunityData(self.community),
                UdpTransportTarget((target, port)),
                ContextData(),
                'trap',
                NotificationType(
                    ObjectIdentity(PAS_ENTERPRISE_OID)
                ).addVarBinds(
                    (ObjectIdentity(ALERT_OID_ID), OctetString(alert.alert_id)),
                    (ObjectIdentity(ALERT_OID_SEVERITY), Integer32(alert.severity.value)),
                    (ObjectIdentity(ALERT_OID_CATEGORY), OctetString(alert.category.value)),
                    (ObjectIdentity(ALERT_OID_NAME), OctetString(alert.name)),
                    (ObjectIdentity(ALERT_OID_MESSAGE), OctetString(alert.message)),
                    (ObjectIdentity(ALERT_OID_SOURCE), OctetString(alert.source)),
                    (ObjectIdentity(ALERT_OID_TIMESTAMP), OctetString(str(alert.timestamp))),
                    (ObjectIdentity(ALERT_OID_DETAILS), OctetString(str(alert.details))),
                )
            )
            
            if error_indication:
                print(f"[SNMP v2c] Notification failed: {error_indication}")
                return False
            
            self._add_to_history(alert)
            print(f"[SNMP v2c] Alert sent: {alert.alert_id} - {alert.name}")
            return True
            
        finally:
            snmp_engine.transportDispatcher.closeDispatcher()
    
    def _add_to_history(self, alert: Alert):
        """Add alert to history, maintaining max size"""
        self._alert_history.append(alert)
        if len(self._alert_history) > self._max_history:
            self._alert_history.pop(0)
    
    def get_alert_history(self, limit: int = 100) -> List[Alert]:
        """Get recent alert history"""
        return self._alert_history[-limit:]
    
    def clear_history(self):
        """Clear alert history"""
        self._alert_history.clear()
    
    # Convenience methods for common alerts
    async def send_system_critical(self, message: str, source: str, details: Dict = None):
        """Send critical system alert"""
        return await self.send_alert(Alert(
            name="SYSTEM_CRITICAL",
            severity=AlertSeverity.CRITICAL,
            category=AlertCategory.SYSTEM,
            message=message,
            source=source,
            details=details or {},
        ))
    
    async def send_database_alert(self, severity: AlertSeverity, message: str, details: Dict = None):
        """Send database-related alert"""
        return await self.send_alert(Alert(
            name="DATABASE_ALERT",
            severity=severity,
            category=AlertCategory.DATABASE,
            message=message,
            source="pas-database",
            details=details or {},
        ))
    
    async def send_telephony_alert(self, severity: AlertSeverity, message: str, details: Dict = None):
        """Send telephony/FreeSWITCH alert"""
        return await self.send_alert(Alert(
            name="TELEPHONY_ALERT",
            severity=severity,
            category=AlertCategory.TELEPHONY,
            message=message,
            source="pas-freeswitch",
            details=details or {},
        ))
    
    async def send_security_alert(self, message: str, details: Dict = None):
        """Send security-related alert"""
        return await self.send_alert(Alert(
            name="SECURITY_ALERT",
            severity=AlertSeverity.MAJOR,
            category=AlertCategory.SECURITY,
            message=message,
            source="pas-security",
            details=details or {},
        ))
    
    async def send_performance_alert(self, severity: AlertSeverity, message: str, details: Dict = None):
        """Send performance-related alert"""
        return await self.send_alert(Alert(
            name="PERFORMANCE_ALERT",
            severity=severity,
            category=AlertCategory.PERFORMANCE,
            message=message,
            source="pas-api-engine",
            details=details or {},
        ))
    
    async def send_availability_alert(self, service: str, available: bool, details: Dict = None):
        """Send service availability alert"""
        severity = AlertSeverity.CLEARED if available else AlertSeverity.CRITICAL
        return await self.send_alert(Alert(
            name=f"SERVICE_{'UP' if available else 'DOWN'}",
            severity=severity,
            category=AlertCategory.AVAILABILITY,
            message=f"Service {service} is {'available' if available else 'unavailable'}",
            source=f"pas-{service}",
            details=details or {},
        ))


# Global alert manager instance
_alert_manager: Optional[SNMPAlertManager] = None


def get_alert_manager() -> SNMPAlertManager:
    """Get or create global alert manager instance"""
    global _alert_manager
    if _alert_manager is None:
        _alert_manager = SNMPAlertManager()
    return _alert_manager


def init_alert_manager(**kwargs) -> SNMPAlertManager:
    """Initialize global alert manager with custom settings"""
    global _alert_manager
    _alert_manager = SNMPAlertManager(**kwargs)
    return _alert_manager


async def send_snmp_trap(
    name: str,
    severity: str,
    message: str,
    category: str = "system",
    source: str = "pas-engine",
    details: Dict = None,
) -> bool:
    """
    Send a simple SNMP trap
    
    Args:
        name: Alert name/identifier
        severity: 'critical', 'major', 'minor', 'warning', 'info', 'cleared'
        message: Alert description
        category: Alert category
        source: Source component
        details: Additional key-value data
    """
    manager = get_alert_manager()

    alert = Alert(
        name=name,
        severity=AlertSeverity[severity.upper()],
        category=AlertCategory(category.lower()),
        message=message,
        source=source,
        details=details or {},
    )

    return await manager.send_alert(alert)


def notify_config_change(action: str, detail: str = "") -> None:
    """Fire a best-effort SNMP trap recording an operator CONFIG CHANGE — a user
    or zone added/edited/removed, or an IP / NTP / IVR-number change. These are
    audit events (an admin changed the system), sent as INFO/SECURITY traps.

    Runs on a daemon thread and swallows every error: it must never delay or fail
    the API request that triggered it. No-op when SNMP is disabled or no NMS host
    is set — so it stays silent until a site actually configures alerting.
    """
    import threading

    def _run():
        try:
            from app import settings_store
            s = settings_store.get_all()
            if str(s.get("snmp_enabled", "false")).lower() != "true" or not s.get("snmp_nms_host"):
                return
            mgr = init_alert_manager(
                nms_host=s.get("snmp_nms_host"),
                nms_port=int(s.get("snmp_nms_port") or 162),
                snmp_version=(s.get("snmp_version") or "v2c"),
                community=(s.get("snmp_community") or "public"),
            )
            alert = Alert(
                name="CONFIG_CHANGE",
                severity=AlertSeverity.INFO,
                category=AlertCategory.SECURITY,
                message=f"{action}: {detail}" if detail else action,
                source="pas-config",
                details={"action": action, "detail": detail},
            )
            asyncio.run(mgr.send_alert(alert))
            print(f"[ConfigTrap] sent: {action} {detail}".rstrip())
        except Exception as e:
            print(f"[ConfigTrap] failed ({action}): {e}")

    threading.Thread(target=_run, name="config-trap", daemon=True).start()
