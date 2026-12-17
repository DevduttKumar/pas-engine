# Dashboard System Health Integration

This document describes the end-to-end integration between the monitoring backend and the dashboard's System Health screen.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        Dashboard (Next.js)                      │
│  ┌───────────────────────────────────────────────────────────┐ │
│  │              SystemHealthPanel.tsx                        │ │
│  │  ┌─────────────┐  ┌─────────────┐  ┌───────────────────┐ │ │
│  │  │ Global      │  │ Infrastructure│  │ Live Logs        │ │ │
│  │  │ Health Cards│  │ Status Grid   │  │ (WebSocket)      │ │ │
│  │  └─────────────┘  └─────────────┘  └───────────────────┘ │ │
│  └───────────────────────────────────────────────────────────┘ │
│                           │                                     │
│              ┌────────────┼────────────┐                       │
│              │            │            │                       │
│              ▼            ▼            ▼                       │
│         HTTP GET    HTTP GET    WebSocket                     │
│              │            │            │                       │
└──────────────┼────────────┼────────────┼───────────────────────┘
               │            │            │
               ▼            ▼            ▼
┌─────────────────────────────────────────────────────────────────┐
│                    PAS Engine API (FastAPI)                     │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │              dashboard_monitoring.py                        ││
│  │  ┌───────────────┐  ┌───────────────┐  ┌───────────────┐   ││
│  │  │ /health       │  │ /health/live  │  │ /logs/ws      │   ││
│  │  │ (Full data)   │  │ (Live metrics)│  │ (Real-time)   │   ││
│  │  └───────────────┘  └───────────────┘  └───────────────┘   ││
│  └─────────────────────────────────────────────────────────────┘│
│                           │                                     │
│              ┌────────────┼────────────┐                       │
│              │            │            │                       │
│              ▼            ▼            ▼                       │
│         ┌────────┐   ┌────────┐   ┌────────┐                 │
│         │Prometheus│ │Health │   │PostgreSQL│                │
│         │Metrics  │   │Checker│   │Logs     │                │
│         └────────┘   └────────┘   └────────┘                 │
└─────────────────────────────────────────────────────────────────┘
```

## API Endpoints

### 1. Get Full Health Data
```http
GET /api/dashboard/health
```

Returns comprehensive health data including:
- Global health score (0-100%)
- Infrastructure component status
- Recent system logs
- Metrics summary

**Response:**
```json
{
  "status": "success",
  "data": {
    "global": {
      "score": 100,
      "change": "+0.0",
      "uptime": "0d 17h",
      "active_nodes": "5/5",
      "latency": 124,
      "status": "healthy"
    },
    "infrastructure": [
      {
        "id": "database",
        "name": "PostgreSQL",
        "status": "ONLINE",
        "response_time_ms": 166.18,
        "metrics": [...],
        "stats": [...]
      }
    ],
    "metrics": {
      "total_announcements": 21,
      "today_announcements": 0,
      "active_zones": 3,
      "active_officers": 1
    },
    "recent_logs": [...]
  }
}
```

### 2. Get Live Metrics (Auto-refresh)
```http
GET /api/dashboard/health/live
```

Lightweight endpoint for periodic refresh (every 5 seconds).
Returns only global health and infrastructure status.

### 3. Get System Logs
```http
GET /api/dashboard/logs?limit=50
```

Fetch recent system logs from the database.

### 4. WebSocket for Real-time Logs
```
ws://localhost:8000/api/dashboard/logs/ws
```

Live WebSocket connection that pushes new log entries as they occur.

## Dashboard Components

### SystemHealthPanel.tsx

Main component that displays:

1. **Global Health Score Cards**
   - Health score percentage
   - Total uptime
   - Active nodes count
   - API latency

2. **Infrastructure Status Grid**
   - PostgreSQL status & metrics
   - Redis cache status
   - MinIO storage status
   - System disk usage
   - Memory usage
   - API Gateway status
   - FreeSWITCH status
   - IVR Engine status

3. **Quick Stats Row**
   - Total announcements
   - Today's announcements
   - Active zones
   - Active officers

4. **Live System Events Log**
   - Real-time log streaming via WebSocket
   - Auto-scroll toggle
   - Log level coloring (INFO, WARN, ERROR)
   - Clear logs button

## Data Flow

### Initial Load
1. Dashboard mounts → calls `fetchDashboardHealth()`
2. Backend queries:
   - HealthChecker for component statuses
   - PostgreSQL for logs and metrics
   - Prometheus registry for API metrics
3. Response aggregated and returned
4. Dashboard renders all sections

### Live Updates
1. Every 5 seconds → calls `fetchLiveMetrics()`
2. Updates global health and infrastructure cards
3. Preserves existing logs (no flicker)

### Real-time Logs
1. WebSocket connection established on mount
2. Backend watches for new database entries
3. New logs pushed to all connected clients
4. Dashboard appends to log list

## Frontend API Functions

Located in `pas-dashboard/lib/api.ts`:

```typescript
// Fetch comprehensive health data
fetchDashboardHealth(): Promise<DashboardHealthData>

// Fetch live metrics (lightweight)
fetchLiveMetrics(): Promise<{ global, infrastructure }>

// Fetch system logs
fetchSystemLogs(limit: number): Promise<LogEntry[]>

// Create WebSocket connection
createLogsWebSocket(onMessage: (log) => void): WebSocket
```

## Backend Service

Located in `pas-backend/app/dashboard_monitoring.py`:

```python
class DashboardMonitoringService:
    async def get_global_health(self) -> Dict
    async def get_infrastructure_nodes(self) -> List[Dict]
    async def get_recent_logs(self, limit: int) -> List[Dict]
    async def get_metrics_summary(self) -> Dict
```

Features:
- 5-second caching for performance
- Parallel data fetching
- Error handling with fallback values

## UI Features

### Visual Indicators
- **Status badges**: ONLINE (green), DEGRADED (yellow), OFFLINE (red)
- **Progress bars**: Color-coded based on percentage (green < 75% < amber < 90% < red)
- **Pulse animation**: Live indicator for real-time updates
- **Last updated**: Timestamp shows data freshness

### Interactive Elements
- **Refresh button**: Manual data refresh with loading state
- **Auto-scroll toggle**: For log window
- **Clear logs**: Remove all displayed logs
- **View Details**: Per-component detail button (placeholder)

### Error Handling
- Loading spinner on initial load
- Error message with retry button on failure
- Graceful degradation (shows cached data if available)
- Connection status indicator

## Configuration

### Environment Variables
```bash
# Backend
DATABASE_URL=postgresql://user:pass@postgres:5432/db
REDIS_URL=redis://redis:6379

# Frontend
NEXT_PUBLIC_API_URL=http://localhost:8000
```

### CORS
Ensure backend allows dashboard origin:
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    ...
)
```

## Performance Optimizations

1. **Caching**: 5-second cache on backend for expensive queries
2. **Incremental Updates**: Live metrics only refresh global state
3. **Pagination**: Logs limited to 50 entries (configurable)
4. **WebSocket**: Push instead of polling for logs
5. **Debouncing**: Refresh button disabled during fetch

## Troubleshooting

### Dashboard shows "Failed to load system health"
- Check API is running: `curl http://localhost:8000/health`
- Check CORS configuration
- Check browser console for network errors

### Logs not updating in real-time
- WebSocket requires ws:// protocol
- Check firewall rules for port 8000
- Check browser console for WebSocket errors

### High latency shown
- Normal for first request (health check queries multiple services)
- Subsequent requests use caching
- Check individual component response times

### Missing infrastructure nodes
- HealthChecker only returns configured components
- Check `dashboard_monitoring.py` for node_map

## Future Enhancements

1. **Historical Charts**: Add time-series graphs using Grafana embedded panels
2. **Alert Acknowledgment**: Allow operators to acknowledge alerts from dashboard
3. **Custom Time Ranges**: Let users select log time ranges
4. **Export Logs**: Download logs as CSV/JSON
5. **Dark/Light Mode**: Respect system preference (partially implemented)
6. **Mobile Responsive**: Optimize grid layout for mobile devices
