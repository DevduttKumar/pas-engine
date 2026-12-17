// API Client for PAS Engine Backend

// Resolution order:
//  1. NEXT_PUBLIC_API_URL if explicitly set at build time (use for fixed/remote APIs).
//  2. Otherwise, in the browser, target the SAME host the dashboard was opened from,
//     on the API port (8000). This makes the appliance work over LAN regardless of the
//     Pi's current IP, with no rebuild needed when that IP changes.
//  3. SSR / build-time fallback: localhost.
export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ||
  (typeof window !== 'undefined'
    ? `${window.location.protocol}//${window.location.hostname}:8000`
    : 'http://localhost:8000');

// Helper to get full API URL
export const getApiUrl = (path: string) => `${API_BASE}${path}`;

// Resolve a TTS audio URL to something the current browser can actually load.
// The backend now returns a RELATIVE path (/api/tts/audio/...). Older DB rows may still
// hold an absolute URL baked with the wrong host (http://localhost:8000/...) — re-host
// those to the Pi we're actually browsing so previously-generated clips play too.
export const resolveAudioUrl = (url?: string | null): string => {
  if (!url) return '';
  if (url.startsWith('/')) return getApiUrl(url);
  const marker = '/api/tts/audio/';
  const i = url.indexOf(marker);
  if (i >= 0) return getApiUrl(url.slice(i));
  return url;
};

// Bearer-token headers for endpoints that require an authenticated admin
// (system/alert configuration). The login JWT is stored as `pas_token`.
function authHeaders(json = false): Record<string, string> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('pas_token') : null;
  const headers: Record<string, string> = {};
  if (json) headers['Content-Type'] = 'application/json';
  if (token) headers['Authorization'] = `Bearer ${token}`;
  return headers;
}

// Central fetch wrapper: attaches the bearer token, and on a 401 (dead / invalid
// session) forces a logout — clears the stored token and sends the user to /login.
// 401 is treated as "session expired" ONLY; the backend uses 400/403/404 for other
// errors (e.g. a wrong current-password is 400, not 401). The login endpoint is
// exempt: a 401 there means bad credentials and is shown inline by the login page.
export async function apiFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('pas_token') : null;
  const headers = new Headers(init?.headers);
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);

  const res = await globalThis.fetch(input, { ...init, headers });

  if (res.status === 401) {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : (input as Request).url;
    if (typeof window !== 'undefined' && !url.includes('/api/auth/login')) {
      localStorage.removeItem('pas_token');
      localStorage.removeItem('pas_user');
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login';
      }
    }
  }
  return res;
}

// Types
export interface Log {
  id: number;
  call_uuid: string;
  officer_name: string;
  zone_name: string;
  status: string;
  created_at: string;
  duration_seconds?: number | null;
}

export interface Passkey {
  id: number;
  name: string;
  passkey?: string;  // PIN code (may not be returned in all responses)
  client_id: number;
  is_active: boolean;
}

export interface Zone {
  id: number;
  zone_number: string;
  zone_name: string;
  client_id: number;
  sip_extension?: string | null;
  is_active: boolean;
}

// API Functions
export interface PaginationInfo {
  page: number;
  limit: number;
  total_count: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

export interface LogsResponse {
  logs: Log[];
  pagination: PaginationInfo;
}

export async function fetchLogs(page: number = 1, limit: number = 20): Promise<LogsResponse> {
  const res = await apiFetch(getApiUrl(`/api/logs?page=${page}&limit=${limit}`));
  const data = await res.json();
  if (data.status === 'success') {
    return {
      logs: data.data,
      pagination: data.pagination
    };
  }
  return {
    logs: [],
    pagination: {
      page: 1,
      limit: 20,
      total_count: 0,
      total_pages: 0,
      has_next: false,
      has_prev: false
    }
  };
}

export async function fetchPasskeys(): Promise<Passkey[]> {
  const res = await apiFetch(getApiUrl('/api/passkeys'));
  const data = await res.json();
  return data.status === 'success' ? data.data : [];
}

// Fetch users with their PINs (for admin view)
export async function fetchUsers(): Promise<Passkey[]> {
  // For now using the same endpoint, but in the future this might be
  // a separate admin endpoint that includes sensitive data like PINs
  const res = await apiFetch(getApiUrl('/api/passkeys'));
  const data = await res.json();
  if (data.status === 'success') {
    // The API doesn't return passkey PINs for security,
    // but we return what we have - UI will handle masked display
    return data.data;
  }
  return [];
}

export async function fetchZones(): Promise<Zone[]> {
  const res = await apiFetch(getApiUrl('/api/zones'));
  const data = await res.json();
  return data.status === 'success' ? data.data : [];
}

export async function createPasskey(name: string, passkey: string) {
  const res = await apiFetch(getApiUrl('/api/passkeys'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client_id: 1, name, passkey }),
  });
  return res.json();
}

export async function updatePasskey(id: number, updates: { name?: string; passkey?: string; is_active?: boolean }) {
  const res = await apiFetch(getApiUrl(`/api/passkeys/${id}`), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
  return res.json();
}

export async function deletePasskey(id: number) {
  const res = await apiFetch(getApiUrl(`/api/passkeys/${id}`), {
    method: 'DELETE',
  });
  return res.json();
}

export async function createZone(values: import('@/types').ZoneFormValues) {
  const res = await apiFetch(getApiUrl('/api/zones'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client_id: 1, ...values }),
  });
  return res.json();
}

export async function updateZone(id: number, updates: Partial<import('@/types').ZoneFormValues> & { is_active?: boolean }) {
  const res = await apiFetch(getApiUrl(`/api/zones/${id}`), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
  return res.json();
}

export async function deleteZone(id: number) {
  const res = await apiFetch(getApiUrl(`/api/zones/${id}`), {
    method: 'DELETE',
  });
  return res.json();
}

/**
 * Open and close a control session on the zone's amplifier.
 *
 * Verifies the amplifier IP, the zone name and the user name in one click, so a
 * mis-typed name shows up at commissioning instead of as silence during a real
 * announcement. The zone must be saved first — the amp is looked up by zone.
 */
export async function testZoneAmp(zoneNumber: string): Promise<{
  status: string; ok: boolean; message: string;
  amp?: { ip: string; zone_name: string; user: string };
}> {
  const body = new URLSearchParams({ zone_number: zoneNumber });
  const res = await apiFetch(getApiUrl('/api/broadcast/test'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  });
  return res.json();
}

export async function fetchClients(): Promise<{ id: number; name: string }[]> {
  const res = await apiFetch(getApiUrl('/api/clients'));
  const data = await res.json();
  return data.status === 'success' ? data.data : [];
}

// Authentication
export async function login(username: string, password: string) {
  const res = await apiFetch(getApiUrl('/api/auth/login'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  return res.json();
}

export async function changePassword(username: string, currentPassword: string, newPassword: string) {
  const res = await apiFetch(getApiUrl('/api/auth/change-password'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, current_password: currentPassword, new_password: newPassword }),
  });
  return res.json();
}

// ==========================================
// SYSTEM HEALTH / MONITORING API
// ==========================================

export interface HealthComponent {
  id: string;
  name: string;
  subtitle: string;
  status: 'ONLINE' | 'OFFLINE' | 'DEGRADED';
  status_color: 'success' | 'error' | 'warning';
  response_time_ms: number;
  message: string;
  details?: Record<string, any>;
  metrics?: { label: string; value: string; percentage: number }[];
  stats?: { label: string; value: string; status?: string }[];
  isPrimary?: boolean;
}

export interface GlobalHealth {
  score: number;
  change: string;
  uptime: string;
  active_nodes: string;
  latency: number;
  status: string;
  last_check: number;
}

export interface LogEntry {
  id: string;
  timestamp: string;
  level: 'INFO' | 'WARN' | 'ERROR' | 'DEBUG' | 'TRACE';
  message: string;
  call_uuid?: string;
  zone?: string;
  officer?: string;
  source?: 'database' | 'api' | 'freeswitch' | 'call' | 'error';
  method?: string;
  path?: string;
  status_code?: number;
  duration_ms?: number;
}

export interface MetricsSummary {
  total_announcements: number;
  today_announcements: number;
  active_zones: number;
  active_officers: number;
  timestamp: number;
}

export interface DashboardHealthData {
  global: GlobalHealth;
  infrastructure: HealthComponent[];
  metrics: MetricsSummary;
  recent_logs: LogEntry[];
}

export async function fetchDashboardHealth(): Promise<DashboardHealthData | null> {
  try {
    const res = await apiFetch(getApiUrl('/api/dashboard/health'));
    const data = await res.json();
    return data.status === 'success' ? data.data : null;
  } catch (error) {
    console.error('Failed to fetch dashboard health:', error);
    return null;
  }
}

export async function fetchLiveMetrics(): Promise<{ global: GlobalHealth; infrastructure: HealthComponent[] } | null> {
  try {
    const res = await apiFetch(getApiUrl('/api/dashboard/health/live'));
    const data = await res.json();
    return data.status === 'success' ? data.data : null;
  } catch (error) {
    console.error('Failed to fetch live metrics:', error);
    return null;
  }
}

export async function fetchSystemLogs(limit: number = 50): Promise<LogEntry[]> {
  try {
    const res = await apiFetch(getApiUrl(`/api/dashboard/logs?limit=${limit}`));
    const data = await res.json();
    return data.status === 'success' ? data.data : [];
  } catch (error) {
    console.error('Failed to fetch system logs:', error);
    return [];
  }
}

export async function fetchMetricsSummary(): Promise<MetricsSummary | null> {
  try {
    const res = await apiFetch(getApiUrl('/api/dashboard/metrics/summary'));
    const data = await res.json();
    return data.status === 'success' ? data.data : null;
  } catch (error) {
    console.error('Failed to fetch metrics summary:', error);
    return null;
  }
}

// WebSocket connection for real-time logs
export function createLogsWebSocket(
  onMessage: (log: LogEntry) => void,
  onError?: () => void,
  onClose?: () => void
): WebSocket | null {
  // Only create WebSocket in browser environment
  if (typeof window === 'undefined') {
    return null;
  }
  
  try {
    // Convert http:// to ws:// or https:// to wss://
    let wsUrl = API_BASE.replace(/^http/, 'ws');
    
    // For production: use current host instead of localhost
    // This handles cases where API is on different host/port
    if (window.location.hostname !== 'localhost') {
      // Extract just the protocol and port from API_BASE
      const apiUrl = new URL(API_BASE);
      // Use current host with API port
      wsUrl = `ws://${window.location.hostname}:${apiUrl.port}`;
    }
    
    wsUrl = wsUrl + '/api/dashboard/logs/ws';
    
    console.log('Connecting to WebSocket:', wsUrl);
    const ws = new WebSocket(wsUrl);
    let pingInterval: NodeJS.Timeout | null = null;
    
    ws.onopen = () => {
      console.log('WebSocket connected');
      // Send ping every 25 seconds to keep connection alive
      pingInterval = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send('ping');
        }
      }, 25000);
    };
    
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        // Ignore keepalive messages
        if (data.type === 'keepalive') {
          return;
        }
        onMessage(data);
      } catch (error) {
        // Not JSON, might be pong response
        if (event.data === 'pong') {
          return;
        }
        console.error('Failed to parse WebSocket message:', error);
      }
    };
    
    ws.onerror = (error) => {
      console.warn('WebSocket error - falling back to polling:', error);
      if (pingInterval) clearInterval(pingInterval);
      if (onError) onError();
    };
    
    ws.onclose = (event) => {
      console.log('WebSocket closed:', event.code, event.reason);
      if (pingInterval) clearInterval(pingInterval);
      if (onClose) onClose();
    };
    
    return ws;
  } catch (error) {
    console.warn('Failed to create WebSocket:', error);
    if (onError) onError();
    return null;
  }
}

// ==========================================
// SETTINGS API (Alerts + IVR dial-in number)
// ==========================================

// Alerts are SNMP traps (email was removed per the client requirement).
export interface AlertSettings {
  snmp_enabled: boolean;
  snmp_nms_host: string;
  snmp_nms_port: string | number;
  snmp_version: string;
  snmp_community: string;
}

export type AlertSettingsUpdate = Partial<AlertSettings>;

export async function fetchAlertSettings(): Promise<AlertSettings | null> {
  const res = await apiFetch(getApiUrl('/api/settings/alerts'), { headers: authHeaders() });
  const data = await res.json();
  return data.status === 'success' ? data.data : null;
}

export async function updateAlertSettings(updates: AlertSettingsUpdate): Promise<AlertSettings | null> {
  const res = await apiFetch(getApiUrl('/api/settings/alerts'), {
    method: 'PUT',
    headers: authHeaders(true),
    body: JSON.stringify(updates),
  });
  const data = await res.json();
  return data.status === 'success' ? data.data : null;
}

export async function sendTestSnmp(): Promise<{ status: string; message: string }> {
  const res = await apiFetch(getApiUrl('/api/settings/alerts/test-snmp'), {
    method: 'POST',
    headers: authHeaders(),
  });
  return res.json();
}

export async function fetchIvrNumber(): Promise<string> {
  const res = await apiFetch(getApiUrl('/api/settings/ivr'), { headers: authHeaders() });
  const data = await res.json();
  return data.status === 'success' ? data.data.number : '';
}

export async function updateIvrNumber(
  number: string
): Promise<{ status: string; message?: string; detail?: string; reloaded?: boolean; data?: { number: string } }> {
  const res = await apiFetch(getApiUrl('/api/settings/ivr'), {
    method: 'PUT',
    headers: authHeaders(true),
    body: JSON.stringify({ number }),
  });
  return res.json();
}

export interface NtpSettings {
  server: string;
  ntp_enabled: boolean;
  synchronized: boolean;
  timezone: string;
}

export async function fetchNtpSettings(): Promise<NtpSettings | null> {
  const res = await apiFetch(getApiUrl('/api/settings/ntp'), { headers: authHeaders() });
  const data = await res.json();
  return data.status === 'success' ? data.data : null;
}

export async function updateNtpServer(
  server: string
): Promise<{ status: string; applied?: boolean; message?: string; detail?: string }> {
  const res = await apiFetch(getApiUrl('/api/settings/ntp'), {
    method: 'PUT',
    headers: authHeaders(true),
    body: JSON.stringify({ server }),
  });
  return res.json();
}

// ---- Network / IP address -------------------------------------------------
// A change staged here is NOT permanent: the device reverts to its old address
// unless it is confirmed, which is what stops a typo from stranding the unit.

export interface PendingIpChange {
  address: string;
  gateway: string;
  seconds_remaining: number;
}

export interface NetworkSettings {
  available: boolean;        // false when the pas-ipcfg daemon can't be reached
  message?: string;          // why, when it can't
  iface?: string;
  address?: string;          // e.g. "192.168.1.40/24"
  gateway?: string;
  connection?: string;
  method?: string;           // "manual" | "auto"
  pending?: PendingIpChange | null;
}

export async function fetchNetworkSettings(): Promise<NetworkSettings | null> {
  const res = await apiFetch(getApiUrl('/api/settings/network'), { headers: authHeaders() });
  const data = await res.json();
  return data.status === 'success' ? data.data : null;
}

export async function updateNetworkAddress(update: {
  address: string;
  netmask: string;
  gateway: string;
  confirm_window?: number;
}): Promise<{ status: string; applied?: boolean; message?: string; detail?: string }> {
  const res = await apiFetch(getApiUrl('/api/settings/network'), {
    method: 'PUT',
    headers: authHeaders(true),
    body: JSON.stringify(update),
  });
  return res.json();
}

export async function confirmNetworkAddress(): Promise<{ status: string; message?: string; detail?: string }> {
  const res = await apiFetch(getApiUrl('/api/settings/network/confirm'), {
    method: 'POST',
    headers: authHeaders(),
  });
  return res.json();
}

export async function revertNetworkAddress(): Promise<{ status: string; message?: string; detail?: string }> {
  const res = await apiFetch(getApiUrl('/api/settings/network/revert'), {
    method: 'POST',
    headers: authHeaders(),
  });
  return res.json();
}

// ==========================================
// FIRST-LOGIN SITE SETUP WIZARD
// ==========================================

export interface SetupStatus {
  setup_complete: boolean;
  ivr_dialin_number: string;
  amp_ip: string;
  ntp_server: string;
  active_zones: number;
  host_ips: string[];
  sip_port: number;
}

export interface SetupCompletePayload {
  current_password?: string;
  new_password?: string;
  ivr_number: string;
  /** Must match the amplifier's own zone number (amp ZONE04 -> "4"). */
  zone_number: string;
  zone_name: string;
  sip_extension: string;
  amp_ip?: string;
  /** The amp's source/"user" slot we identify as, e.g. PSB01. */
  amp_user?: string;
  officer_name?: string;
  officer_pin?: string;
  ntp_server?: string;
}

export async function fetchSetupStatus(): Promise<SetupStatus | null> {
  const res = await apiFetch(getApiUrl('/api/setup/status'), { headers: authHeaders() });
  if (res.status === 401 || res.status === 403) return null;
  const data = await res.json();
  return data.status === 'success' ? data.data : null;
}

export async function completeSetup(
  payload: SetupCompletePayload
): Promise<{ status: string; message?: string; detail?: string; data?: any }> {
  const res = await apiFetch(getApiUrl('/api/setup/complete'), {
    method: 'POST',
    headers: authHeaders(true),
    body: JSON.stringify(payload),
  });
  return res.json();
}
