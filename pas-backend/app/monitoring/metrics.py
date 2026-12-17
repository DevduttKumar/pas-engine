"""
Prometheus Metrics Collection Module

Provides custom metrics for the PAS Engine:
- HTTP request metrics (latency, count, errors)
- Business metrics (announcements, IVR calls, zone locks)
- System integration metrics (FreeSWITCH, database, etc.)
"""

import time
from functools import wraps
from typing import Callable, Optional
from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    Info,
    CollectorRegistry,
    generate_latest,
    CONTENT_TYPE_LATEST,
)
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

# Create a custom registry for PAS metrics
REGISTRY = CollectorRegistry()

# ==========================================
# HTTP Metrics
# ==========================================
http_requests_total = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'handler', 'status'],
    registry=REGISTRY,
)

http_request_duration_seconds = Histogram(
    'http_request_duration_seconds',
    'HTTP request duration in seconds',
    ['method', 'handler'],
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
    registry=REGISTRY,
)

http_request_size_bytes = Histogram(
    'http_request_size_bytes',
    'HTTP request size in bytes',
    ['method', 'handler'],
    buckets=[100, 1000, 10000, 100000, 1000000],
    registry=REGISTRY,
)

http_response_size_bytes = Histogram(
    'http_response_size_bytes',
    'HTTP response size in bytes',
    ['method', 'handler'],
    buckets=[100, 1000, 10000, 100000, 1000000],
    registry=REGISTRY,
)

# ==========================================
# PAS Business Metrics
# ==========================================
pas_announcements_total = Counter(
    'pas_announcements_total',
    'Total announcements processed',
    ['zone', 'status'],
    registry=REGISTRY,
)

pas_announcement_duration_seconds = Histogram(
    'pas_announcement_duration_seconds',
    'Time to process an announcement',
    ['zone'],
    buckets=[1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0],
    registry=REGISTRY,
)

pas_ivr_calls_total = Counter(
    'pas_ivr_calls_total',
    'Total IVR calls handled',
    ['status', 'termination_reason'],
    registry=REGISTRY,
)

pas_ivr_call_duration_seconds = Histogram(
    'pas_ivr_call_duration_seconds',
    'IVR call duration',
    ['status'],
    buckets=[10.0, 30.0, 60.0, 120.0, 300.0, 600.0],
    registry=REGISTRY,
)

pas_zone_locks_active = Gauge(
    'pas_zone_locks_active',
    'Currently locked zones',
    ['zone'],
    registry=REGISTRY,
)

pas_zone_lock_duration_seconds = Histogram(
    'pas_zone_lock_duration_seconds',
    'Duration of zone locks',
    ['zone'],
    buckets=[1.0, 5.0, 10.0, 30.0, 60.0, 120.0],
    registry=REGISTRY,
)

pas_pin_attempts_total = Counter(
    'pas_pin_attempts_total',
    'PIN verification attempts',
    ['result'],
    registry=REGISTRY,
)

pas_recordings_total = Counter(
    'pas_recordings_total',
    'Total recordings processed',
    ['status'],
    registry=REGISTRY,
)

pas_tts_requests_total = Counter(
    'pas_tts_requests_total',
    'TTS requests',
    ['voice', 'cache_hit'],
    registry=REGISTRY,
)

pas_tts_duration_seconds = Histogram(
    'pas_tts_duration_seconds',
    'TTS generation duration',
    ['voice', 'cache_hit'],
    buckets=[0.1, 0.5, 1.0, 2.5, 5.0, 10.0],
    registry=REGISTRY,
)

# ==========================================
# System Integration Metrics
# ==========================================
pas_freeswitch_events_total = Counter(
    'pas_freeswitch_events_total',
    'FreeSWITCH events processed',
    ['event_type'],
    registry=REGISTRY,
)

pas_db_query_duration_seconds = Histogram(
    'pas_db_query_duration_seconds',
    'Database query duration',
    ['operation', 'table'],
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0],
    registry=REGISTRY,
)

pas_redis_operation_duration_seconds = Histogram(
    'pas_redis_operation_duration_seconds',
    'Redis operation duration',
    ['operation'],
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1],
    registry=REGISTRY,
)

# ==========================================
# Application Info
# ==========================================
pas_info = Info(
    'pas_engine',
    'PAS Engine information',
    registry=REGISTRY,
)


def set_app_info(version: str, environment: str):
    """Set application information metrics"""
    pas_info.info({
        'version': version,
        'environment': environment,
    })


class MetricsMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware to collect HTTP metrics"""
    
    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        
        # Get handler name
        handler = request.url.path
        method = request.method
        
        # Process request
        try:
            response = await call_next(request)
            status = str(response.status_code)
        except Exception as e:
            status = "500"
            raise e
        finally:
            # Record metrics
            duration = time.time() - start_time
            http_requests_total.labels(
                method=method,
                handler=handler,
                status=status,
            ).inc()
            
            http_request_duration_seconds.labels(
                method=method,
                handler=handler,
            ).observe(duration)
        
        return response


def metrics_middleware():
    """Factory function for metrics middleware"""
    return MetricsMiddleware


def track_request(method: str, handler: str, status: int, duration: float):
    """Manually track an HTTP request"""
    http_requests_total.labels(
        method=method,
        handler=handler,
        status=str(status),
    ).inc()
    
    http_request_duration_seconds.labels(
        method=method,
        handler=handler,
    ).observe(duration)


def get_metrics_registry() -> CollectorRegistry:
    """Get the Prometheus registry"""
    return REGISTRY


def generate_metrics() -> bytes:
    """Generate Prometheus metrics output"""
    return generate_latest(REGISTRY)


# ==========================================
# Decorators for function-level metrics
# ==========================================
def timed(metric: Histogram):
    """Decorator to time function execution"""
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs):
            start = time.time()
            try:
                return func(*args, **kwargs)
            finally:
                metric.observe(time.time() - start)
        return wrapper
    return decorator


def counted(metric: Counter, labels: Optional[dict] = None):
    """Decorator to count function calls"""
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs):
            if labels:
                metric.labels(**labels).inc()
            else:
                metric.inc()
            return func(*args, **kwargs)
        return wrapper
    return decorator


# Convenience functions for business metrics
def record_announcement(zone: str, status: str, duration: float):
    """Record announcement metrics"""
    pas_announcements_total.labels(zone=zone, status=status).inc()
    pas_announcement_duration_seconds.labels(zone=zone).observe(duration)


def record_ivr_call(status: str, reason: str, duration: float):
    """Record IVR call metrics"""
    pas_ivr_calls_total.labels(status=status, termination_reason=reason).inc()
    pas_ivr_call_duration_seconds.labels(status=status).observe(duration)


def record_zone_lock(zone: str):
    """Record zone lock acquisition"""
    pas_zone_locks_active.labels(zone=zone).inc()


def record_zone_unlock(zone: str, duration: float):
    """Record zone lock release"""
    pas_zone_locks_active.labels(zone=zone).dec()
    pas_zone_lock_duration_seconds.labels(zone=zone).observe(duration)


def record_pin_attempt(result: str):
    """Record PIN attempt"""
    pas_pin_attempts_total.labels(result=result).inc()


def record_recording(status: str):
    """Record recording metrics"""
    pas_recordings_total.labels(status=status).inc()


def record_tts_request(voice: str, cache_hit: bool, duration: float):
    """Record TTS metrics"""
    cache_label = "true" if cache_hit else "false"
    pas_tts_requests_total.labels(voice=voice, cache_hit=cache_label).inc()
    pas_tts_duration_seconds.labels(voice=voice, cache_hit=cache_label).observe(duration)


def record_db_query(operation: str, table: str, duration: float):
    """Record database query metrics"""
    pas_db_query_duration_seconds.labels(operation=operation, table=table).observe(duration)


def record_redis_operation(operation: str, duration: float):
    """Record Redis operation metrics"""
    pas_redis_operation_duration_seconds.labels(operation=operation).observe(duration)


def record_freeswitch_event(event_type: str):
    """Record FreeSWITCH event"""
    pas_freeswitch_events_total.labels(event_type=event_type).inc()
