"""
Health Check Module

Provides comprehensive health checks for all system components.
"""

import asyncio
import time
from enum import Enum
from typing import Dict, List, Callable, Optional, Any
from dataclasses import dataclass, field
import os

import asyncpg
import redis.asyncio as redis


class HealthStatus(Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass
class ComponentHealth:
    """Health status of a single component"""
    name: str
    status: HealthStatus
    response_time_ms: float
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    last_check: float = field(default_factory=time.time)


@dataclass
class SystemHealth:
    """Overall system health"""
    status: HealthStatus
    timestamp: float
    version: str
    environment: str
    components: List[ComponentHealth]
    response_time_ms: float


class HealthChecker:
    """Comprehensive health checker for PAS Engine components"""
    
    def __init__(
        self,
        db_url: str = None,
        redis_url: str = None,
        freeswitch_host: str = None,
        freeswitch_port: int = None,
    ):
        self.db_url = db_url or os.getenv('DATABASE_URL') or (
            f"postgresql://{os.getenv('DB_USER', 'pas_admin')}:{os.getenv('DB_PASSWORD', 'super_secret_password')}"
            f"@{os.getenv('DB_HOST', 'localhost')}:{os.getenv('DB_PORT', '5432')}/{os.getenv('DB_NAME', 'pas_engine')}"
        )
        self.redis_url = redis_url or os.getenv('REDIS_URL', 'redis://localhost:6379')
        self.freeswitch_host = freeswitch_host or os.getenv('FREESWITCH_HOST') or os.getenv('FS_ESL_HOST', 'localhost')
        self.freeswitch_port = freeswitch_port or int(os.getenv('FREESWITCH_ESL_PORT') or os.getenv('FS_ESL_PORT', '8021'))
        
        self.version = os.getenv('SERVICE_VERSION', '1.0.0')
        self.environment = os.getenv('ENVIRONMENT', 'production')
        
        # Custom checkers
        self._custom_checkers: Dict[str, Callable] = {}
    
    def register_checker(self, name: str, checker: Callable):
        """Register a custom health checker"""
        self._custom_checkers[name] = checker
    
    async def check_all(self) -> SystemHealth:
        """Run all health checks"""
        start_time = time.time()
        
        # Run all checks in parallel
        checks = await asyncio.gather(
            self._check_database(),
            self._check_redis(),
            self._check_disk_space(),
            self._check_memory(),
            self._check_freeswitch(),
            *[
                self._run_custom_checker(name, checker)
                for name, checker in self._custom_checkers.items()
            ],
            return_exceptions=True,
        )
        
        # Filter out exceptions
        components = []
        for check in checks:
            if isinstance(check, Exception):
                components.append(ComponentHealth(
                    name="unknown",
                    status=HealthStatus.UNHEALTHY,
                    response_time_ms=0,
                    message=f"Check failed with exception: {str(check)}"
                ))
            else:
                components.append(check)
        
        # Determine overall status
        response_time_ms = (time.time() - start_time) * 1000
        
        # Filter out optional components (freeswitch) for overall status
        # FreeSWITCH is on host network and may not be reachable from container
        critical_components = [c for c in components if c.name != 'freeswitch']
        
        if any(c.status == HealthStatus.UNHEALTHY for c in critical_components):
            overall_status = HealthStatus.UNHEALTHY
        elif any(c.status == HealthStatus.DEGRADED for c in critical_components):
            overall_status = HealthStatus.DEGRADED
        else:
            overall_status = HealthStatus.HEALTHY
        
        return SystemHealth(
            status=overall_status,
            timestamp=time.time(),
            version=self.version,
            environment=self.environment,
            components=components,
            response_time_ms=response_time_ms,
        )
    
    async def _check_database(self) -> ComponentHealth:
        """Check PostgreSQL connectivity"""
        start = time.time()
        
        try:
            if not self.db_url:
                return ComponentHealth(
                    name="database",
                    status=HealthStatus.UNKNOWN,
                    response_time_ms=0,
                    message="Database URL not configured"
                )
            
            conn = await asyncpg.connect(self.db_url)
            try:
                result = await conn.fetchval('SELECT 1')
                response_time = (time.time() - start) * 1000
                
                if result == 1:
                    return ComponentHealth(
                        name="database",
                        status=HealthStatus.HEALTHY,
                        response_time_ms=response_time,
                        message="Connected",
                        details={"url_masked": self._mask_url(self.db_url)}
                    )
                else:
                    return ComponentHealth(
                        name="database",
                        status=HealthStatus.UNHEALTHY,
                        response_time_ms=response_time,
                        message="Unexpected query result"
                    )
            finally:
                await conn.close()
                
        except Exception as e:
            return ComponentHealth(
                name="database",
                status=HealthStatus.UNHEALTHY,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Connection failed: {str(e)}"
            )
    
    async def _check_redis(self) -> ComponentHealth:
        """Check Redis connectivity"""
        start = time.time()
        
        try:
            if not self.redis_url:
                return ComponentHealth(
                    name="redis",
                    status=HealthStatus.UNKNOWN,
                    response_time_ms=0,
                    message="Redis URL not configured"
                )
            
            r = redis.from_url(self.redis_url)
            try:
                pong = await r.ping()
                info = await r.info('server')
                response_time = (time.time() - start) * 1000
                
                if pong:
                    return ComponentHealth(
                        name="redis",
                        status=HealthStatus.HEALTHY,
                        response_time_ms=response_time,
                        message="Connected",
                        details={
                            "version": info.get('redis_version'),
                            "mode": info.get('redis_mode', 'standalone'),
                        }
                    )
                else:
                    return ComponentHealth(
                        name="redis",
                        status=HealthStatus.UNHEALTHY,
                        response_time_ms=response_time,
                        message="Ping failed"
                    )
            finally:
                await r.close()
                
        except Exception as e:
            return ComponentHealth(
                name="redis",
                status=HealthStatus.UNHEALTHY,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Connection failed: {str(e)}"
            )
    
    async def _check_disk_space(self) -> ComponentHealth:
        """Check disk space availability"""
        start = time.time()
        
        try:
            import shutil
            stat = shutil.disk_usage('/')
            
            total_gb = stat.total / (1024**3)
            free_gb = stat.free / (1024**3)
            used_percent = (stat.used / stat.total) * 100
            
            response_time = (time.time() - start) * 1000
            
            if used_percent > 95:
                status = HealthStatus.UNHEALTHY
                message = f"Critical disk usage: {used_percent:.1f}%"
            elif used_percent > 85:
                status = HealthStatus.DEGRADED
                message = f"High disk usage: {used_percent:.1f}%"
            else:
                status = HealthStatus.HEALTHY
                message = f"Disk usage: {used_percent:.1f}%"
            
            return ComponentHealth(
                name="disk",
                status=status,
                response_time_ms=response_time,
                message=message,
                details={
                    "total_gb": round(total_gb, 2),
                    "free_gb": round(free_gb, 2),
                    "used_percent": round(used_percent, 2),
                }
            )
            
        except Exception as e:
            return ComponentHealth(
                name="disk",
                status=HealthStatus.UNKNOWN,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Check failed: {str(e)}"
            )
    
    async def _check_memory(self) -> ComponentHealth:
        """Check memory and CPU usage"""
        start = time.time()
        
        try:
            import psutil
            mem = psutil.virtual_memory()
            cpu_percent = psutil.cpu_percent(interval=0.1)
            
            response_time = (time.time() - start) * 1000
            
            if mem.percent > 95 or cpu_percent > 95:
                status = HealthStatus.UNHEALTHY
                message = f"Critical usage - RAM: {mem.percent}%, CPU: {cpu_percent}%"
            elif mem.percent > 85 or cpu_percent > 85:
                status = HealthStatus.DEGRADED
                message = f"High usage - RAM: {mem.percent}%, CPU: {cpu_percent}%"
            else:
                status = HealthStatus.HEALTHY
                message = f"RAM: {mem.percent}%, CPU: {cpu_percent}%"
            
            return ComponentHealth(
                name="memory",
                status=status,
                response_time_ms=response_time,
                message=message,
                details={
                    "total_mb": mem.total // (1024**2),
                    "available_mb": mem.available // (1024**2),
                    "percent": mem.percent,
                    "cpu_percent": cpu_percent
                }
            )
            
        except ImportError:
            return ComponentHealth(
                name="memory",
                status=HealthStatus.UNKNOWN,
                response_time_ms=0,
                message="psutil not installed"
            )
        except Exception as e:
            return ComponentHealth(
                name="memory",
                status=HealthStatus.UNKNOWN,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Check failed: {str(e)}"
            )
    
    async def _check_freeswitch(self) -> ComponentHealth:
        """Check FreeSWITCH connectivity via ESL port"""
        start = time.time()
        
        try:
            import socket
            
            # Try to connect to FreeSWITCH ESL port
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            
            result = sock.connect_ex((self.freeswitch_host, self.freeswitch_port))
            sock.close()
            
            response_time = (time.time() - start) * 1000
            
            if result == 0:
                return ComponentHealth(
                    name="freeswitch",
                    status=HealthStatus.HEALTHY,
                    response_time_ms=response_time,
                    message="Connected",
                    details={
                        "host": self.freeswitch_host,
                        "port": self.freeswitch_port,
                    }
                )
            else:
                return ComponentHealth(
                    name="freeswitch",
                    status=HealthStatus.UNHEALTHY,
                    response_time_ms=response_time,
                    message=f"Connection refused (error {result})",
                    details={
                        "host": self.freeswitch_host,
                        "port": self.freeswitch_port,
                        "error_code": result,
                    }
                )
                
        except Exception as e:
            return ComponentHealth(
                name="freeswitch",
                status=HealthStatus.UNHEALTHY,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Connection failed: {str(e)}",
                details={
                    "host": self.freeswitch_host,
                    "port": self.freeswitch_port,
                }
            )
    
    async def _run_custom_checker(self, name: str, checker: Callable) -> ComponentHealth:
        """Run a custom health checker"""
        start = time.time()
        
        try:
            if asyncio.iscoroutinefunction(checker):
                result = await checker()
            else:
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(None, checker)
            
            response_time = (time.time() - start) * 1000
            
            if isinstance(result, ComponentHealth):
                result.response_time_ms = response_time
                return result
            elif isinstance(result, dict):
                return ComponentHealth(
                    name=name,
                    status=HealthStatus(result.get('status', 'healthy')),
                    response_time_ms=response_time,
                    message=result.get('message', ''),
                    details=result.get('details', {})
                )
            else:
                return ComponentHealth(
                    name=name,
                    status=HealthStatus.HEALTHY,
                    response_time_ms=response_time,
                    message=str(result)
                )
                
        except Exception as e:
            return ComponentHealth(
                name=name,
                status=HealthStatus.UNHEALTHY,
                response_time_ms=(time.time() - start) * 1000,
                message=f"Check failed: {str(e)}"
            )
    
    def _mask_url(self, url: str) -> str:
        """Mask sensitive parts of a URL"""
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            if parsed.password:
                return f"{parsed.scheme}://{parsed.username}:****@{parsed.hostname}:{parsed.port}{parsed.path}"
            return url
        except:
            return "***masked***"


def to_dict(health: SystemHealth) -> Dict[str, Any]:
    """Convert SystemHealth to dictionary"""
    return {
        "status": health.status.value,
        "timestamp": health.timestamp,
        "version": health.version,
        "environment": health.environment,
        "response_time_ms": round(health.response_time_ms, 2),
        "components": [
            {
                "name": c.name,
                "status": c.status.value,
                "response_time_ms": round(c.response_time_ms, 2),
                "message": c.message,
                "details": c.details,
            }
            for c in health.components
        ]
    }
