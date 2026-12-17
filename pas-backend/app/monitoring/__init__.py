"""
PAS Engine Monitoring Module

Provides:
- Prometheus-format metrics (/metrics) and structured JSON logging
- Health checks (/health, /ready, /live)
- SNMP v3 alerting for NMS integration
"""

from .metrics import get_metrics_registry, metrics_middleware, track_request
from .logger import get_logger, setup_logging
from .health import HealthChecker, HealthStatus
from .snmp_alerts import SNMPAlertManager, send_snmp_trap, init_alert_manager
from .storage_alerts import (
    StorageMonitor, StorageAlert, StorageAlertType, StorageMetrics,
    get_storage_monitor, init_storage_monitor, check_storage_now, get_storage_status
)

__all__ = [
    # Metrics
    'get_metrics_registry',
    'metrics_middleware',
    'track_request',
    
    # Logging
    'get_logger',
    'setup_logging',

    # Health
    'HealthChecker',
    'HealthStatus',
    
    # SNMP
    'SNMPAlertManager',
    'send_snmp_trap',
    'init_alert_manager',
    
    # Storage Monitoring
    'StorageMonitor',
    'StorageAlert',
    'StorageAlertType',
    'StorageMetrics',
    'get_storage_monitor',
    'init_storage_monitor',
    'check_storage_now',
    'get_storage_status',
]
