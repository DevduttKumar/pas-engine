"""
Structured Logging Module with Loki Integration

Provides JSON-formatted logs with trace correlation for Loki ingestion.
"""

import json
import logging
import logging.handlers
import sys
import traceback
from datetime import datetime
from typing import Any, Dict, Optional
import os

# Log level from environment
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO').upper()
SERVICE_NAME = os.getenv('OTEL_SERVICE_NAME', 'pas-api-engine')


class JSONFormatter(logging.Formatter):
    """JSON formatter for structured logging"""
    
    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            'time': datetime.utcnow().isoformat() + 'Z',
            'level': record.levelname,
            'msg': record.getMessage(),
            'service': SERVICE_NAME,
            'logger': record.name,
        }
        
        # Add extra fields
        if hasattr(record, 'trace_id'):
            log_data['trace_id'] = record.trace_id
        if hasattr(record, 'span_id'):
            log_data['span_id'] = record.span_id
        if hasattr(record, 'service'):
            log_data['service'] = record.service
        if hasattr(record, 'extra'):
            log_data.update(record.extra)
        
        # Add exception info
        if record.exc_info:
            log_data['exception'] = traceback.format_exception(*record.exc_info)
        
        # Add source location
        log_data['source'] = {
            'file': record.pathname,
            'line': record.lineno,
            'function': record.funcName,
        }
        
        return json.dumps(log_data, default=str)


class LokiHandler(logging.Handler):
    """Handler that sends logs to Loki (via Promtail or directly)"""
    
    def __init__(self, url: str = 'http://loki:3100', labels: Optional[Dict[str, str]] = None):
        super().__init__()
        self.url = url
        self.labels = labels or {'service': SERVICE_NAME}
        self.formatter = JSONFormatter()
    
    def emit(self, record: logging.LogRecord):
        try:
            # Format the log entry
            log_entry = self.format(record)
            
            # Could implement direct Loki push here
            # For now, rely on Promtail to scrape logs
            # This handler just ensures proper formatting
            
        except Exception:
            self.handleError(record)


class ContextualLogger:
    """Logger wrapper that adds context to all log entries"""
    
    def __init__(self, logger: logging.Logger, context: Dict[str, Any] = None):
        self._logger = logger
        self._context = context or {}
    
    def _log(self, level: int, msg: str, extra: Dict[str, Any] = None, **kwargs):
        """Internal log method with context merging"""
        merged_extra = {**self._context}
        if extra:
            merged_extra.update(extra)
        if kwargs:
            merged_extra.update(kwargs)
        
        # Create adapter with extra fields
        adapter = logging.LoggerAdapter(self._logger, merged_extra)
        adapter.log(level, msg)
    
    def debug(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        self._log(logging.DEBUG, msg, extra, **kwargs)
    
    def info(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        self._log(logging.INFO, msg, extra, **kwargs)
    
    def warning(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        self._log(logging.WARNING, msg, extra, **kwargs)
    
    def error(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        self._log(logging.ERROR, msg, extra, **kwargs)
    
    def critical(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        self._log(logging.CRITICAL, msg, extra, **kwargs)
    
    def exception(self, msg: str, extra: Dict[str, Any] = None, **kwargs):
        """Log exception with traceback"""
        merged_extra = {**self._context}
        if extra:
            merged_extra.update(extra)
        if kwargs:
            merged_extra.update(kwargs)
        
        adapter = logging.LoggerAdapter(self._logger, merged_extra)
        adapter.exception(msg)
    
    def bind(self, **context) -> 'ContextualLogger':
        """Create a new logger with additional context"""
        new_context = {**self._context, **context}
        return ContextualLogger(self._logger, new_context)
    
    def with_trace(self, trace_id: str, span_id: str = None) -> 'ContextualLogger':
        """Add trace context to logger"""
        context = {'trace_id': trace_id}
        if span_id:
            context['span_id'] = span_id
        return self.bind(**context)


def setup_logging(
    level: str = LOG_LEVEL,
    format_type: str = 'json',
    log_file: Optional[str] = None,
):
    """Setup structured logging for the application"""
    
    # Get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, level))
    
    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    
    if format_type == 'json':
        formatter = JSONFormatter()
    else:
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
    
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
    
    # File handler if specified
    if log_file:
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10*1024*1024,  # 10MB
            backupCount=5,
        )
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)
    
    # Reduce noise from third-party libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('requests').setLevel(logging.WARNING)
    
    return root_logger


def get_logger(name: str, **context) -> ContextualLogger:
    """Get a contextual logger instance"""
    logger = logging.getLogger(name)
    return ContextualLogger(logger, context)


# Default application logger
app_logger = get_logger('pas.engine')


# Convenience functions
def log_request(
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
    client_ip: str = None,
    user_agent: str = None,
    extra: Dict[str, Any] = None,
):
    """Log an HTTP request"""
    log_data = {
        'method': method,
        'path': path,
        'status_code': status_code,
        'duration_ms': round(duration_ms, 2),
    }
    if client_ip:
        log_data['client_ip'] = client_ip
    if user_agent:
        log_data['user_agent'] = user_agent
    if extra:
        log_data.update(extra)
    
    app_logger.info('HTTP request', extra=log_data)


def log_announcement(
    announcement_id: str,
    zone: str,
    action: str,
    status: str,
    duration_ms: float = None,
    error: str = None,
):
    """Log announcement processing"""
    log_data = {
        'announcement_id': announcement_id,
        'zone': zone,
        'action': action,
        'status': status,
    }
    if duration_ms:
        log_data['duration_ms'] = round(duration_ms, 2)
    if error:
        log_data['error'] = error
    
    if status == 'error':
        app_logger.error('Announcement processing failed', extra=log_data)
    else:
        app_logger.info('Announcement processed', extra=log_data)


def log_ivr_event(
    call_id: str,
    event_type: str,
    details: Dict[str, Any] = None,
):
    """Log IVR event"""
    log_data = {
        'call_id': call_id,
        'event_type': event_type,
    }
    if details:
        log_data['details'] = details
    
    app_logger.info('IVR event', extra=log_data)


def log_zone_operation(
    zone: str,
    operation: str,  # 'lock', 'unlock', 'announce'
    success: bool,
    details: Dict[str, Any] = None,
):
    """Log zone operation"""
    log_data = {
        'zone': zone,
        'operation': operation,
        'success': success,
    }
    if details:
        log_data['details'] = details
    
    if success:
        app_logger.info('Zone operation', extra=log_data)
    else:
        app_logger.error('Zone operation failed', extra=log_data)
