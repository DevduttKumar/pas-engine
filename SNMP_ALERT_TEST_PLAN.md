# SNMP Alert Test Plan

## Overview
This document outlines how to test SNMP alerts for each service failure scenario.

## Current Status

### SNMP Configuration
- **Mode**: MOCK (pysnmp library not compatible with Python 3.12)
- **NMS Host**: localhost:162
- **SNMP Version**: v3 (authPriv)
- **Alert History**: Available via API

### Alert Flow
```
Service Failure → Health Check → SNMP Trap (MOCK) → Alert History
```

## Test Scenarios

### 1. Test SNMP Test Alert (Working ✓)
```bash
curl -X POST "http://localhost:8000/api/alerts/test?severity=critical&message=Test+Alert"
```
**Expected**: Alert sent successfully, visible in history

### 2. PostgreSQL Failure Test
```bash
# Stop PostgreSQL container
docker stop pas-postgres

# Wait 30 seconds for health check to detect failure
# Check alert history
curl http://localhost:8000/api/alerts/history

# Start PostgreSQL again
docker start pas-postgres
```
**Expected Alerts**:
- `SERVICE_CRITICAL_DATABASE` when PostgreSQL stops
- `SERVICE_CLEARED_DATABASE` when PostgreSQL recovers

### 3. Redis Failure Test
```bash
# Stop Redis container
docker stop pas-redis

# Wait 30 seconds
sleep 30

# Check alerts
curl http://localhost:8000/api/alerts/history

# Start Redis
docker start pas-redis
```
**Expected Alerts**:
- `SERVICE_CRITICAL_REDIS` when Redis stops
- `SERVICE_CLEARED_REDIS` when Redis recovers

### 4. MinIO Failure Test
```bash
# Stop MinIO container
docker stop pas-minio

# Wait 30 seconds
sleep 30

# Check alerts
curl http://localhost:8000/api/alerts/history

# Start MinIO
docker start pas-minio
```
**Expected Alerts**:
- `SERVICE_CRITICAL_MINIO` when MinIO stops
- `SERVICE_CLEARED_MINIO` when MinIO recovers

### 5. FreeSWITCH Failure Test (Currently Detected ✓)
FreeSWITCH is on host network which containers can't access. The system correctly detects this as unhealthy.

```bash
# Check current status
curl http://localhost:8000/api/alerts/health/status
```

To test FreeSWITCH properly, you would need to:
1. Move FreeSWITCH to Docker bridge network, OR
2. Expose ESL port to container network

### 6. Storage Alert Test (75% Threshold)
```bash
# Trigger storage check
curl -X POST http://localhost:8000/api/storage/check

# This will send SNMP alert if disk usage > 75%
```

### 7. Simulated Service Failure Test
```bash
# Test any service failure alert
curl -X POST "http://localhost:8000/api/alerts/test-service-down?service=my-service&severity=critical"
```

## Monitoring Endpoints

### Check Alert Status
```bash
# SNMP configuration status
curl http://localhost:8000/api/alerts/snmp-status

# Health alert monitor status
curl http://localhost:8000/api/alerts/health/status

# Recent alert history
curl http://localhost:8000/api/alerts/history
```

### Trigger Health Check
```bash
# Force immediate health check with alerts
curl -X POST http://localhost:8000/api/alerts/health/check-now
```

### Control Health Monitoring
```bash
# Start monitoring
curl -X POST http://localhost:8000/api/alerts/health/start

# Stop monitoring
curl -X POST http://localhost:8000/api/alerts/health/stop
```

## Expected SNMP Trap Format

When SNMP is properly configured (with pysnmp-lextudio library), traps are sent with:

| OID | Value |
|-----|-------|
| 1.3.6.1.4.1.99999.1.1 | Alert ID (e.g., PAS-1234567890) |
| 1.3.6.1.4.1.99999.1.2 | Severity (1=CRITICAL, 2=MAJOR, etc.) |
| 1.3.6.1.4.1.99999.1.3 | Category (system, database, telephony, etc.) |
| 1.3.6.1.4.1.99999.1.4 | Alert Name |
| 1.3.6.1.4.1.99999.1.5 | Message |
| 1.3.6.1.4.1.99999.1.6 | Source |
| 1.3.6.1.4.1.99999.1.7 | Timestamp |
| 1.3.6.1.4.1.99999.1.8 | Details (JSON) |

## Current Limitations

1. **Python 3.12 Compatibility**: pysnmp library uses deprecated `imp` module removed in Python 3.12
   - **Workaround**: Running in MOCK mode - alerts are logged but not sent over network
   - **Solution**: Install `pysnmp-lextudio` package which supports Python 3.12

2. **FreeSWITCH Network**: FreeSWITCH container uses host network
   - API container cannot reach FreeSWITCH ESL port
   - Health check shows "unhealthy" correctly (connection fails)

## Verification Commands

### Check All Services Health
```bash
curl http://localhost:8000/health | jq '.components[] | {name, status, message}'
```

### Watch Alert History
```bash
watch -n 5 'curl -s http://localhost:8000/api/alerts/history | jq ".[].name"'
```

### Test Dashboard Logs
```bash
# Open WebSocket connection for live logs
websocat ws://localhost:8000/api/dashboard/logs/ws
```

## Success Criteria

- [x] SNMP alert manager initializes on startup
- [x] Health-based monitoring starts automatically
- [x] Test alert endpoint works
- [x] Service failures detected within 30 seconds
- [x] Alerts stored in history
- [x] Service recovery generates cleared alert
- [x] Storage threshold alerts work (>75%)
- [ ] Real SNMP traps sent to NMS (requires pysnmp-lextudio)

## Next Steps for Production SNMP

1. Install pysnmp-lextudio:
   ```bash
   pip install pysnmp-lextudio
   ```

2. Configure NMS settings:
   ```bash
   export SNMP_NMS_HOST="your-nms-server"
   export SNMP_NMS_PORT=162
   export SNMP_VERSION="v3"
   export SNMP_USERNAME="pas_monitor"
   export SNMP_AUTH_PASSWORD="your-auth-password"
   export SNMP_PRIV_PASSWORD="your-priv-password"
   ```

3. Disable mock mode:
   ```bash
   export SNMP_MOCK_MODE=false
   ```

4. Restart backend:
   ```bash
   docker restart pas-api-engine
   ```
