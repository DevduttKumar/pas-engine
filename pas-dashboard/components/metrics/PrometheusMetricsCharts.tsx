'use client';

import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';
import { API_BASE, apiFetch } from '@/lib/api';

interface PrometheusMetricsChartsProps {
  isDarkMode?: boolean;
}

interface ChartDataPoint {
  timestamp: number;
  timeLabel: string;
  cpu: number | null;
  memory: number | null;
  disk: number | null;
  responseTime: number | null;
}

interface MetricHistory {
  timestamps: number[];
  values: (number | null)[];
}


const COLORS = {
  primary: '#3b82f6',
  success: '#10b981',
  warning: '#f59e0b',
  purple: '#8b5cf6',
};

// Fetch current metric value from the backend health API instead of Prometheus
const fetchHealthMetrics = async (): Promise<ChartDataPoint | null> => {
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    
    // We use the root /health endpoint that provides CPU/Memory/Disk
    const response = await apiFetch(`${API_BASE}/health`, { signal: controller.signal });
    clearTimeout(timeout);
    
    if (!response.ok) return null;
    
    const data = await response.json();
    
    let memory = null;
    let disk = null;
    let cpu = null;
    
    if (data.components) {
      const memComponent = data.components.find((c: any) => c.name === 'memory');
      if (memComponent && memComponent.details) {
        memory = memComponent.details.percent;
        cpu = memComponent.details.cpu_percent;
      }
      
      const diskComponent = data.components.find((c: any) => c.name === 'disk');
      if (diskComponent && diskComponent.details) {
        disk = diskComponent.details.used_percent;
      }
    }
    
    return {
      timestamp: Date.now(),
      timeLabel: formatTimeLabel(Date.now()),
      cpu: cpu,
      memory: memory,
      disk: disk,
      responseTime: data.response_time_ms || null,
    };
  } catch (err) {
    return null;
  }
};

// We don't have historical metrics anymore without Prometheus, so we start empty and build them live.
const fetchMetricHistory = async (): Promise<MetricHistory> => {
  return { timestamps: [], values: [] };
};

// Format timestamp to HH:MM
const formatTimeLabel = (timestamp: number): string => {
  return new Date(timestamp).toLocaleTimeString('en-US', { 
    hour: '2-digit', 
    minute: '2-digit',
    hour12: false 
  });
};

export const PrometheusMetricsCharts: React.FC<PrometheusMetricsChartsProps> = ({ isDarkMode = false }) => {
  const [chartData, setChartData] = useState<ChartDataPoint[]>([]);
  const [currentValues, setCurrentValues] = useState({
    cpu: null as number | null,
    memory: null as number | null,
    disk: null as number | null,
    responseTime: null as number | null,
  });
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingHistory, setIsLoadingHistory] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const intervalRef = useRef<NodeJS.Timeout | null>(null);
  const historyLoadedRef = useRef(false);

  // Load 12 hours of historical data on mount
  const loadHistoricalData = useCallback(async () => {
    setIsLoadingHistory(true);
    
    // Without Prometheus, we don't have historical metrics.
    // Initial fetch to populate the first point
    const current = await fetchHealthMetrics();
    
    if (current) {
      setChartData([current]);
      setCurrentValues({
        cpu: current.cpu,
        memory: current.memory,
        disk: current.disk,
        responseTime: current.responseTime,
      });
    }
    
    historyLoadedRef.current = true;
    setIsLoadingHistory(false);
    setLastUpdated(new Date());
  }, []);

  // Fetch current metrics and add to chart
  const fetchCurrentMetrics = useCallback(async () => {
    setIsLoading(true);
    
    const current = await fetchHealthMetrics();
    
    if (!current) {
      setIsLoading(false);
      return;
    }

    setCurrentValues({ 
      cpu: current.cpu, 
      memory: current.memory, 
      disk: current.disk, 
      responseTime: current.responseTime 
    });

    setChartData(prev => {
      const maxDataPoints = 30; // Keep last 30 points
      const newData = [...prev];
      
      if (newData.length >= maxDataPoints) {
        newData.shift();
      }
      
      newData.push(current);
      
      return newData;
    });
    
    setLastUpdated(new Date());
    setIsLoading(false);
  }, []);

  // Initial load - fetch history first
  useEffect(() => {
    loadHistoricalData().then(() => {
      // After history is loaded, start fetching current metrics
      fetchCurrentMetrics();
    });
    
    // Set up interval for real-time updates
    const interval = setInterval(fetchCurrentMetrics, 30000);
    intervalRef.current = interval;
    
    return () => {
      if (intervalRef.current) clearInterval(intervalRef.current);
    };
  }, [loadHistoricalData, fetchCurrentMetrics]);

  const cardBg = isDarkMode ? 'bg-gray-800' : 'bg-white';
  const cardBorder = isDarkMode ? 'border-gray-700' : 'border-gray-200';
  const textColor = isDarkMode ? 'text-white' : 'text-gray-900';
  const subTextColor = isDarkMode ? 'text-gray-400' : 'text-gray-500';
  const chartGridColor = isDarkMode ? '#374151' : '#e5e7eb';

  const CustomTooltip = ({ active, payload, label }: any) => {
    if (active && payload && payload.length) {
      return (
        <div className={`${cardBg} ${cardBorder} border rounded-lg p-3 shadow-lg`}>
          <p className={`text-sm ${subTextColor} mb-2`}>{label}</p>
          {payload.map((entry: any, index: number) => {
            if (entry.value === null || entry.value === undefined) return null;
            return (
              <div key={index} className="flex items-center gap-2 mb-1">
                <span 
                  className="w-3 h-3 rounded-full" 
                  style={{ backgroundColor: entry.color }}
                />
                <span className={`text-sm ${subTextColor}`}>{entry.name}:</span>
                <span className={`text-base font-semibold ${textColor}`}>
                  {entry.value?.toFixed(2)}{entry.unit || ''}
                </span>
              </div>
            );
          })}
        </div>
      );
    }
    return null;
  };

  // Generate ticks for X-axis - show every Nth label based on data length
  const getTicks = () => {
    if (chartData.length === 0) return [];
    const interval = Math.ceil(chartData.length / 6); // Show ~6 labels
    return chartData.filter((_, i) => i % interval === 0).map(d => d.timeLabel);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <h3 className={`text-lg font-semibold ${textColor}`}>System Metrics</h3>
        <div className="flex items-center gap-4">
          {(isLoadingHistory || (isLoading && chartData.length === 0)) ? (
            <span className={`text-sm ${subTextColor} flex items-center gap-2`}>
              <span className="inline-block w-4 h-4 border-2 border-current border-t-transparent rounded-full animate-spin"></span>
              {isLoadingHistory ? 'Loading 12h history...' : 'Loading...'}
            </span>
          ) : lastUpdated && (
            <span className={`text-sm ${subTextColor}`}>
              Last updated: {lastUpdated.toLocaleTimeString()}
            </span>
          )}
          <button
            onClick={fetchCurrentMetrics}
            disabled={isLoading}
            className={`px-3 py-1.5 text-sm rounded-lg transition-colors ${
              isLoading 
                ? (isDarkMode ? 'bg-gray-700 text-gray-500' : 'bg-gray-200 text-gray-400')
                : (isDarkMode ? 'bg-gray-700 hover:bg-gray-600 text-white' : 'bg-gray-100 hover:bg-gray-200 text-gray-700')
            }`}
          >
            Refresh
          </button>
        </div>
      </div>

      {/* Charts Stacked Vertically */}
      <div className="space-y-6">
        {/* System Resources */}
        <div className={`${cardBg} ${cardBorder} border rounded-lg p-4`}>
          <div className="flex items-center justify-between mb-4">
            <h4 className={`font-medium ${textColor}`}>System Resources</h4>
            <div className="flex items-center gap-3">
              {currentValues.cpu !== null && (
                <span className={`text-sm font-bold ${isDarkMode ? 'text-blue-400' : 'text-blue-600'}`}>
                  CPU: {currentValues.cpu.toFixed(1)}%
                </span>
              )}
              {currentValues.memory !== null && (
                <span className={`text-sm font-bold ${isDarkMode ? 'text-green-400' : 'text-green-600'}`}>
                  Mem: {currentValues.memory.toFixed(1)}%
                </span>
              )}
            </div>
          </div>
          
          {chartData.length === 0 ? (
            <div className="h-[200px] flex items-center justify-center">
              <span className={`text-sm ${subTextColor}`}>No data available</span>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={chartData} margin={{ top: 5, right: 10, left: 10, bottom: 30 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={chartGridColor} />
                <XAxis 
                  dataKey="timeLabel" 
                  stroke={isDarkMode ? '#9ca3af' : '#6b7280'} 
                  fontSize={10}
                  interval={0}
                  angle={-45}
                  textAnchor="end"
                  height={50}
                  tick={{fontSize: 9}}
                  ticks={getTicks()}
                />
                <YAxis 
                  stroke={isDarkMode ? '#9ca3af' : '#6b7280'} 
                  fontSize={12} 
                  unit="%"
                  domain={[0, 100]}
                  width={45}
                />
                <Tooltip content={<CustomTooltip />} />
                <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '10px' }} />
                <Line
                  type="monotone"
                  dataKey="cpu"
                  name="CPU"
                  stroke={COLORS.primary}
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
                <Line
                  type="monotone"
                  dataKey="memory"
                  name="Memory"
                  stroke={COLORS.success}
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
                <Line
                  type="monotone"
                  dataKey="disk"
                  name="Disk"
                  stroke={COLORS.warning}
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>

        {/* API Response Time */}
        <div className={`${cardBg} ${cardBorder} border rounded-lg p-4`}>
          <div className="flex items-center justify-between mb-4">
            <h4 className={`font-medium ${textColor}`}>API Response Time</h4>
            <div className="flex items-center gap-2">
              {currentValues.responseTime !== null && currentValues.responseTime > 0 ? (
                <span className={`text-lg font-bold ${isDarkMode ? 'text-purple-400' : 'text-purple-600'}`}>
                  {currentValues.responseTime.toFixed(0)}ms
                </span>
              ) : (
                <span className={`text-lg font-bold ${isDarkMode ? 'text-gray-500' : 'text-gray-400'}`}>
                  --
                </span>
              )}
              <span className={`text-xs px-2 py-1 rounded-full ${isDarkMode ? 'bg-purple-900/50 text-purple-300' : 'bg-purple-100 text-purple-700'}`}>
                avg
              </span>
            </div>
          </div>
          
          {chartData.length === 0 ? (
            <div className="h-[200px] flex items-center justify-center">
              <span className={`text-sm ${subTextColor}`}>No data available</span>
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={chartData} margin={{ top: 5, right: 10, left: 10, bottom: 30 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={chartGridColor} />
                <XAxis 
                  dataKey="timeLabel" 
                  stroke={isDarkMode ? '#9ca3af' : '#6b7280'} 
                  fontSize={10}
                  interval={0}
                  angle={-45}
                  textAnchor="end"
                  height={50}
                  tick={{fontSize: 9}}
                  ticks={getTicks()}
                />
                <YAxis stroke={isDarkMode ? '#9ca3af' : '#6b7280'} fontSize={12} width={50} unit="ms" />
                <Tooltip content={<CustomTooltip />} />
                <Line
                  type="monotone"
                  dataKey="responseTime"
                  name="Response Time"
                  stroke={COLORS.purple}
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>
    </div>
  );
};

export default PrometheusMetricsCharts;
