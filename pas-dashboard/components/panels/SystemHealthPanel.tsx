'use client';

import React, { useState, useEffect, useRef } from 'react';
import { PrometheusMetricsCharts } from '../metrics/PrometheusMetricsCharts';
import { API_BASE, apiFetch } from '@/lib/api';

interface SystemHealthPanelProps {
  isDarkMode?: boolean;
}

interface ServiceStatus {
  id: string;
  name: string;
  status: 'operational' | 'degraded' | 'down' | 'unknown';
  uptime: number;
  history: ('up' | 'down' | 'degraded' | 'unknown')[];
  lastChecked: string;
}

interface LogEntry {
  id: string;
  timestamp: string;
  level: 'INFO' | 'WARN' | 'ERROR';
  message: string;
  source: string;
}

type LogSource = 'all' | 'api' | 'call' | 'freeswitch' | 'database' | 'alert';

const WS_BASE = API_BASE.replace('http', 'ws');

const LOG_SOURCES: { value: LogSource; label: string }[] = [
  { value: 'all', label: 'All Logs' },
  { value: 'alert', label: 'Alerts' },
  { value: 'api', label: 'API Logs' },
  { value: 'call', label: 'Call Logs' },
  { value: 'freeswitch', label: 'FreeSWITCH Logs' },
  { value: 'database', label: 'Database Logs' },
];

// Fetch real health status from the backend API directly instead of Prometheus
const fetchServiceStatus = async (): Promise<any> => {
  try {
    // The health endpoint is mounted at the root /health, not /api/monitoring/health
    const response = await apiFetch(`${API_BASE}/health`);
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null;
  }
};

// Calculate uptime percentage from history
const calculateUptime = (history: ('up' | 'down' | 'degraded' | 'unknown')[]): number => {
  if (!history || history.length === 0) return 99.9;
  
  // Only count days with known status (not 'unknown')
  const knownDays = history.filter(h => h !== 'unknown');
  if (knownDays.length === 0) return 99.9;
  
  const upDays = knownDays.filter(h => h === 'up').length;
  const totalKnown = knownDays.length;
  
  return (upDays / totalKnown) * 100;
};

// Fetch real historical uptime data from the backend
const fetchUptimeHistory = async (serviceName: string, days: number = 90): Promise<('up' | 'down' | 'degraded' | 'unknown')[]> => {
  try {
    const response = await apiFetch(`${API_BASE}/api/monitoring/uptime-history?days=${days}`);
    if (!response.ok) {
      console.warn(`Failed to fetch uptime history: ${response.statusText}`);
      return [];
    }
    
    const data = await response.json();
    if (!data.data || typeof data.data !== 'object') {
      console.warn('Invalid uptime history response format');
      return [];
    }

    // API returns: { data: { service_name: { "2026-05-13": "up", "2026-05-12": "down", ... } } }
    const serviceData = data.data[serviceName];
    if (!serviceData) {
      console.warn(`No data found for service: ${serviceName}`);
      return [];
    }

    // Build 90-day history array from oldest to newest
    const history: ('up' | 'down' | 'degraded' | 'unknown')[] = [];
    const startDate = new Date();
    startDate.setDate(startDate.getDate() - (days - 1));
    
    for (let i = 0; i < days; i++) {
      const currentDate = new Date(startDate);
      currentDate.setDate(currentDate.getDate() + i);
      const dateStr = currentDate.toISOString().split('T')[0];
      
      const status = serviceData[dateStr];
      if (status && (status === 'up' || status === 'down' || status === 'degraded')) {
        history.push(status as 'up' | 'down' | 'degraded');
      } else {
        history.push('unknown');
      }
    }
    
    return history;
  } catch (err) {
    console.error(`Error fetching uptime history for ${serviceName}:`, err);
    return [];
  }
};

// Status Badge component
const StatusBadge = ({ status, isDarkMode }: { status: string; isDarkMode?: boolean }) => {
  const colors = {
    operational: isDarkMode ? 'text-emerald-400' : 'text-emerald-600',
    degraded: isDarkMode ? 'text-amber-400' : 'text-amber-600',
    down: isDarkMode ? 'text-red-400' : 'text-red-600',
    unknown: isDarkMode ? 'text-gray-400' : 'text-gray-500',
  };
  
  const labels = {
    operational: 'Operational',
    degraded: 'Degraded',
    down: 'Down',
    unknown: 'Unknown',
  };
  
  return (
    <span className={`text-sm font-medium ${colors[status as keyof typeof colors] || colors.unknown}`}>
      {labels[status as keyof typeof labels] || status}
    </span>
  );
};

// Status Icon component
const StatusIcon = ({ status }: { status: string }) => {
  if (status === 'operational') {
    return (
      <div className="w-5 h-5 rounded-full bg-emerald-500 flex items-center justify-center flex-shrink-0">
        <svg className="w-3 h-3 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M5 13l4 4L19 7" />
        </svg>
      </div>
    );
  }
  if (status === 'degraded') {
    return (
      <div className="w-5 h-5 rounded-full bg-amber-500 flex items-center justify-center flex-shrink-0">
        <svg className="w-3 h-3 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
      </div>
    );
  }
  if (status === 'down') {
    return (
      <div className="w-5 h-5 rounded-full bg-red-500 flex items-center justify-center flex-shrink-0">
        <svg className="w-3 h-3 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M6 18L18 6M6 6l12 12" />
        </svg>
      </div>
    );
  }
  return (
    <div className="w-5 h-5 rounded-full bg-gray-400 flex items-center justify-center flex-shrink-0">
      <span className="text-white text-xs">?</span>
    </div>
  );
};

// Uptime History Bar component
const UptimeHistoryBar = ({ 
  history, 
  isDarkMode 
}: { 
  history: ('up' | 'down' | 'degraded' | 'unknown')[]; 
  isDarkMode?: boolean;
}) => {
  if (!history || history.length === 0) {
    return <div className={`h-8 w-full rounded ${isDarkMode ? 'bg-gray-700' : 'bg-gray-200'}`} />;
  }
  
  return (
    <div className="flex items-center gap-[2px] h-8 w-full">
      {history.slice(0, 90).map((status, index) => {
        const bgColor = status === 'up' 
          ? 'bg-emerald-400' 
          : status === 'degraded' 
            ? 'bg-amber-400' 
            : status === 'down'
              ? 'bg-red-400'
              : isDarkMode ? 'bg-gray-700' : 'bg-gray-300';
        const daysAgo = 89 - index;
        const dayLabel = daysAgo === 0 ? 'Today' : daysAgo === 1 ? '1 day ago' : `${daysAgo} days ago`;
        const statusLabel = status === 'unknown' ? 'No data' : status;
        return (
          <div
            key={index}
            className={`flex-1 rounded-sm ${bgColor} hover:opacity-80 transition-opacity`}
            style={{ minWidth: '2px', height: '100%' }}
            title={`${dayLabel}: ${statusLabel}`}
          />
        );
      })}
    </div>
  );
};

// Log level badge
const LogLevelBadge = ({ level, isDarkMode }: { level: string; isDarkMode?: boolean }) => {
  const colors = {
    INFO: isDarkMode ? 'bg-blue-500/20 text-blue-300' : 'bg-blue-100 text-blue-700',
    WARN: isDarkMode ? 'bg-amber-500/20 text-amber-300' : 'bg-amber-100 text-amber-700',
    ERROR: isDarkMode ? 'bg-red-500/20 text-red-300' : 'bg-red-100 text-red-700',
  };
  
  return (
    <span className={`px-2 py-0.5 text-xs font-medium rounded ${colors[level as keyof typeof colors] || colors.INFO}`}>
      {level}
    </span>
  );
};

export const SystemHealthPanel: React.FC<SystemHealthPanelProps> = ({ isDarkMode = false }) => {
  const [services, setServices] = useState<ServiceStatus[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [filteredLogs, setFilteredLogs] = useState<LogEntry[]>([]);
  const [selectedLogSource, setSelectedLogSource] = useState<LogSource>('all');
  const [isLoading, setIsLoading] = useState(true);
  const [logsLoading, setLogsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const logsEndRef = useRef<HTMLDivElement>(null);

  // Fetch health data with real backend status
  const fetchHealthData = async () => {
    try {
      // Fetch service statuses from the API directly
      const healthData = await fetchServiceStatus();

      const servicesData: ServiceStatus[] = [];
      
      const getStatusFromHealth = (componentName: string) => {
        if (!healthData || !healthData.components) return 'unknown';
        const comp = healthData.components.find((c: any) => c.name === componentName);
        if (!comp) return 'unknown';
        // The API returns lowercase "healthy" and "degraded"
        if (comp.status === 'healthy' || comp.status === 'HEALTHY') return 'operational';
        if (comp.status === 'degraded' || comp.status === 'DEGRADED') return 'degraded';
        return 'down';
      };

      // 1. PostgreSQL Database
      const dbStatus = getStatusFromHealth('database');
      const dbHistory = await fetchUptimeHistory('database', 90);
      servicesData.push({
        id: 'database',
        name: 'PostgreSQL Database',
        status: dbStatus === 'unknown' ? 'operational' : dbStatus,
        uptime: calculateUptime(dbHistory.length > 0 ? dbHistory : [dbStatus === 'operational' ? 'up' : dbStatus === 'degraded' ? 'degraded' : 'down']),
        history: dbHistory.length > 0 ? dbHistory : ['unknown'],
        lastChecked: new Date().toISOString(),
      });
      
      // 2. FreeSWITCH IVR
      const fsStatus = getStatusFromHealth('freeswitch');
      const fsHistory = await fetchUptimeHistory('freeswitch', 90);
      servicesData.push({
        id: 'freeswitch',
        name: 'FreeSWITCH IVR',
        status: fsStatus === 'unknown' ? 'operational' : fsStatus,
        uptime: calculateUptime(fsHistory.length > 0 ? fsHistory : [fsStatus === 'operational' ? 'up' : fsStatus === 'degraded' ? 'degraded' : 'down']),
        history: fsHistory.length > 0 ? fsHistory : ['unknown'],
        lastChecked: new Date().toISOString(),
      });
      
      // 3. Redis Cache
      const redisStatus = getStatusFromHealth('redis');
      const redisHistory = await fetchUptimeHistory('redis', 90);
      servicesData.push({
        id: 'redis',
        name: 'Redis Cache',
        status: redisStatus === 'unknown' ? 'operational' : redisStatus,
        uptime: calculateUptime(redisHistory.length > 0 ? redisHistory : [redisStatus === 'operational' ? 'up' : redisStatus === 'degraded' ? 'degraded' : 'down']),
        history: redisHistory.length > 0 ? redisHistory : ['unknown'],
        lastChecked: new Date().toISOString(),
      });
      
      // 4. API Engine - Always check if API is responding
      const apiStatus = healthData ? 'operational' : 'down';
      const apiHistory = await fetchUptimeHistory('api', 90);
      servicesData.push({
        id: 'api',
        name: 'API Engine',
        status: apiStatus,
        uptime: calculateUptime(apiHistory.length > 0 ? apiHistory : [apiStatus === 'operational' ? 'up' : 'down']),
        history: apiHistory.length > 0 ? apiHistory : ['unknown'],
        lastChecked: new Date().toISOString(),
      });
      
      setServices(servicesData);
      setLastUpdated(new Date());
      setError(null);
    } catch (err) {
      setError('Failed to fetch health data');
    } finally {
      setIsLoading(false);
    }
  };

  // Fetch logs from API
  const fetchRealLogs = async (source?: LogSource) => {
    setLogsLoading(true);
    try {
      const url = source && source !== 'all' 
        ? `${API_BASE}/api/dashboard/logs?source=${source}&limit=50`
        : `${API_BASE}/api/dashboard/logs?limit=50`;
      
      const response = await fetch(url);
      const data = await response.json();
      
      if (data.status === 'success' && data.data) {
        const transformedLogs = data.data.map((log: any) => ({
          id: log.id,
          // Use the server's real per-log timestamp as-is (now always ISO-8601 UTC). The
          // old fallback to new Date() stamped every row with the fetch time — which is
          // exactly why they all looked identical.
          timestamp: log.timestamp,
          level: log.level,
          message: log.message,
          source: log.source,
        }));
        
        setLogs(transformedLogs);
      } else {
        setLogs([]);
      }
    } catch (err) {
      console.error('Failed to fetch logs:', err);
      setLogs([]);
    } finally {
      setLogsLoading(false);
    }
  };

  // Filter logs when source changes
  useEffect(() => {
    if (selectedLogSource === 'all') {
      setFilteredLogs(logs);
    } else {
      setFilteredLogs(logs.filter(log => log.source === selectedLogSource));
    }
  }, [selectedLogSource, logs]);

  // WebSocket connection for real-time logs
  const connectWebSocket = () => {
    try {
      const ws = new WebSocket(`${WS_BASE}/api/dashboard/logs/ws`);
      
      ws.onopen = () => {
        console.log('WebSocket connected');
        setWsConnected(true);
      };
      
      ws.onmessage = (event) => {
        try {
          const log = JSON.parse(event.data);
          setLogs(prev => {
            const newLog = {
              id: log.id || Date.now().toString(),
              timestamp: log.timestamp || new Date().toISOString(),
              level: log.level || 'INFO',
              message: log.message || '',
              source: log.source || 'api',
            };
            const newLogs = [newLog, ...prev].slice(0, 100);
            return newLogs;
          });
        } catch (e) {
          console.error('Failed to parse WebSocket message:', e);
        }
      };
      
      ws.onclose = () => {
        console.log('WebSocket disconnected');
        setWsConnected(false);
        setTimeout(connectWebSocket, 5000);
      };
      
      ws.onerror = (error) => {
        console.error('WebSocket error:', error);
        setWsConnected(false);
      };
      
      wsRef.current = ws;
    } catch (err) {
      console.error('Failed to connect WebSocket:', err);
    }
  };

  // Initial data fetch
  useEffect(() => {
    fetchHealthData();
    fetchRealLogs(selectedLogSource);
    connectWebSocket();
    
    // Refresh health data every 30 seconds
    const healthInterval = setInterval(fetchHealthData, 30000);
    
    return () => {
      clearInterval(healthInterval);
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, []);

  // Fetch logs when source changes
  useEffect(() => {
    fetchRealLogs(selectedLogSource);
  }, [selectedLogSource]);

  const formatTimestamp = (timestamp: string) => {
    // Server timestamps are ISO-8601 UTC (…Z). Parse and show DATE + time in the viewer's
    // LOCAL timezone (e.g. IST on-site), so every row reads consistently — and the date
    // makes clock-skew on the appliance obvious. 'en-CA' gives YYYY-MM-DD.
    const date = new Date(timestamp);
    if (isNaN(date.getTime())) {
      return timestamp;
    }
    const d = date.toLocaleDateString('en-CA');
    const t = date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false
    });
    return `${d} ${t}`;
  };

  const operationalCount = services.filter(s => s.status === 'operational').length;
  const totalCount = services.length;

  return (
    <div className="flex flex-col gap-6 min-h-0 overflow-y-auto pb-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className={`text-2xl font-semibold tracking-tight ${isDarkMode ? 'text-white' : 'text-gray-900'}`}
              style={{ fontFamily: 'Space Grotesk, sans-serif' }}>
            System Status
          </h2>
          <p className={`text-sm mt-1 ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
            Real-time service health and performance metrics
          </p>
        </div>
        
        <div className="flex items-center gap-3">
          {lastUpdated && (
            <span className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
              Last updated: {lastUpdated.toLocaleTimeString()}
            </span>
          )}
          <button
            onClick={fetchHealthData}
            disabled={isLoading}
            className={`p-2 rounded-lg transition-colors ${
              isDarkMode ? 'hover:bg-gray-700 text-gray-400' : 'hover:bg-gray-100 text-gray-600'
            }`}
            title="Refresh"
          >
            <span className="material-symbols-outlined">refresh</span>
          </button>
        </div>
      </div>

      {/* Overall Status Banner */}
      <div className={`p-4 rounded-lg border ${
        operationalCount === totalCount
          ? isDarkMode ? 'bg-emerald-900/20 border-emerald-700/50' : 'bg-emerald-50 border-emerald-200'
          : isDarkMode ? 'bg-amber-900/20 border-amber-700/50' : 'bg-amber-50 border-amber-200'
      }`}>
        <div className="flex items-center gap-3">
          <div className={`w-3 h-3 rounded-full ${operationalCount === totalCount ? 'bg-emerald-500' : 'bg-amber-500'} animate-pulse`} />
          <div>
            <p className={`font-medium ${
              operationalCount === totalCount
                ? isDarkMode ? 'text-emerald-300' : 'text-emerald-800'
                : isDarkMode ? 'text-amber-300' : 'text-amber-800'
            }`}>
              {operationalCount === totalCount ? 'All Systems Operational' : 'Some Systems Degraded'}
            </p>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-600'}`}>
              {operationalCount} of {totalCount} services running smoothly
            </p>
          </div>
        </div>
      </div>

      {/* Core Services and System Metrics - Side by Side */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Core Services */}
        <div className={`rounded-lg border overflow-hidden ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
          <div className={`px-6 py-4 border-b ${isDarkMode ? 'border-gray-700 bg-gray-900/50' : 'border-gray-200 bg-gray-50'}`}>
            <div className="flex items-center justify-between">
              <h3 className={`font-semibold ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>
                Core Services
              </h3>
              <span className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                {totalCount} components
              </span>
            </div>
          </div>
          
          <div className="divide-y divide-gray-200 dark:divide-gray-700">
            {isLoading ? (
              <div className="px-6 py-8 flex items-center justify-center">
                <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500"></div>
              </div>
            ) : services.length === 0 ? (
              <div className={`px-6 py-8 text-center ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                No service data available
              </div>
            ) : (
              services.map((service) => (
                <div key={service.id} className={`px-6 py-6 ${isDarkMode ? 'hover:bg-gray-700/30' : 'hover:bg-gray-50'} transition-colors`}>
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-3">
                      <StatusIcon status={service.status} />
                      <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>
                        {service.name}
                      </span>
                    </div>
                    <div className="flex items-center gap-4">
                      <StatusBadge status={service.status} isDarkMode={isDarkMode} />
                      <span className={`text-sm font-medium ${isDarkMode ? 'text-gray-300' : 'text-gray-600'}`}>
                        {service.uptime.toFixed(2)}% uptime
                      </span>
                    </div>
                  </div>
                  
                  {/* Uptime History Bar */}
                  <div className="mt-3">
                    <UptimeHistoryBar history={service.history} isDarkMode={isDarkMode} />
                    <div className={`flex justify-between mt-1 text-xs ${isDarkMode ? 'text-gray-500' : 'text-gray-400'}`}>
                      <span>90 days ago</span>
                      <span>Today</span>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Prometheus API Metrics */}
        <div className="h-full flex flex-col">
          <PrometheusMetricsCharts isDarkMode={isDarkMode} />
        </div>
      </div>

      {/* Live Logs Section with Source Dropdown */}
      <div className={`h-[500px] rounded-lg border overflow-hidden flex flex-col ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
        <div className={`px-6 py-4 border-b ${isDarkMode ? 'border-gray-700 bg-gray-900/50' : 'border-gray-200 bg-gray-50'}`}>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <span className="material-symbols-outlined text-gray-500">terminal</span>
              <h3 className={`font-semibold ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>
                Live System Logs
              </h3>
            </div>
            <div className="flex items-center gap-3">
              {/* Log Source Dropdown */}
              <select
                value={selectedLogSource}
                onChange={(e) => setSelectedLogSource(e.target.value as LogSource)}
                className={`px-3 py-1.5 text-sm rounded-lg border ${
                  isDarkMode 
                    ? 'bg-gray-700 border-gray-600 text-white' 
                    : 'bg-white border-gray-300 text-gray-900'
                }`}
              >
                {LOG_SOURCES.map((source) => (
                  <option key={source.value} value={source.value}>
                    {source.label}
                  </option>
                ))}
              </select>
              
              {/* Connection Status */}
              <div className="flex items-center gap-2">
                <span className={`relative flex h-2 w-2 ${wsConnected ? '' : 'hidden'}`}>
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                </span>
                <span className={`text-xs ${wsConnected ? (isDarkMode ? 'text-emerald-400' : 'text-emerald-600') : (isDarkMode ? 'text-gray-500' : 'text-gray-400')}`}>
                  {wsConnected ? 'Live' : 'Disconnected'}
                </span>
              </div>
            </div>
          </div>
        </div>
        
        <div className={`flex-1 overflow-y-auto min-h-0 ${isDarkMode ? 'bg-gray-900' : 'bg-gray-50'}`}>
          {logsLoading ? (
            <div className="flex items-center justify-center h-32">
              <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-500"></div>
            </div>
          ) : filteredLogs.length === 0 ? (
            <div className={`flex items-center justify-center h-32 ${isDarkMode ? 'text-gray-500' : 'text-gray-400'}`}>
              <span className="material-symbols-outlined mr-2">info</span>
              No logs found for selected source
            </div>
          ) : (
            <div className="divide-y divide-gray-200 dark:divide-gray-700">
              {filteredLogs.filter(log => log.message && log.message.trim().length > 0).map((log, index) => (
                <div key={log.id || index} className={`px-6 py-3 ${isDarkMode ? 'hover:bg-gray-800' : 'hover:bg-white'} transition-colors`}>
                  <div className="flex items-start gap-3">
                    <span className={`text-xs font-mono ${isDarkMode ? 'text-gray-500' : 'text-gray-400'} pt-0.5 w-40 shrink-0 whitespace-nowrap`}>
                      {formatTimestamp(log.timestamp)}
                    </span>
                    <LogLevelBadge level={log.level} isDarkMode={isDarkMode} />
                    <span className={`text-xs font-medium ${isDarkMode ? 'text-gray-400' : 'text-gray-500'} pt-0.5 w-24`}>
                      {log.source}
                    </span>
                    <span className={`text-sm ${isDarkMode ? 'text-gray-300' : 'text-gray-700'} flex-1`}>
                      {log.message}
                    </span>
                  </div>
                </div>
              ))}
              <div ref={logsEndRef} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default SystemHealthPanel;
