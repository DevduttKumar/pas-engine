// Global TypeScript Types

export interface Log {
  id: number;
  call_uuid: string;
  officer_name: string;
  zone_name: string;
  status: string;
  created_at: string;
  duration_seconds?: number | null;
  caller_number?: string | null;
  fail_reason?: string | null;
}

export interface Passkey {
  id: number;
  name: string;
  passkey?: string;  // PIN code (may not be returned in all responses)
  client_id: number;
  is_active: boolean;
}

// How announcements reach the zone's hardware. Broadcasting is RTP-only —
// the amp has no SIP stack; it receives G.711 RTP packets:
// 'rtp_unicast'   — streamed direct to the amp's IP (one zone = one amp).
// 'rtp_multicast' — streamed to a group; every subscribed speaker plays.
export type BroadcastMode = 'rtp_unicast' | 'rtp_multicast';

// Which engine on the appliance transmits the packets. Both produce identical
// RTP on the wire — the choice exists for A/B testing against amp firmware.
export type RtpSender = 'auto' | 'gstreamer' | 'raw';

export interface Zone {
  id: number;
  zone_number: string;
  zone_name: string;
  client_id: number;
  sip_extension?: string | null;
  ip_address?: string | null;
  broadcast_mode?: BroadcastMode;
  rtp_address?: string | null;
  rtp_port?: number | null;
  rtp_sender?: RtpSender;
  /** The amp's "user"/source slot we identify as, e.g. PSB01. */
  amp_source_name?: string | null;
  /** Override for the amp's zone name; normally derived from zone_number. */
  amp_zone_name?: string | null;
  amp_control_port?: number | null;
  is_active: boolean;
  client_name?: string;
}

// Payload shared by the Add/Edit Zone modals.
export interface ZoneFormValues {
  zone_number: string;
  zone_name: string;
  broadcast_mode: BroadcastMode;
  ip_address?: string;
  rtp_address?: string;
  rtp_port?: number;
  rtp_sender?: RtpSender;
  amp_source_name?: string;
  amp_zone_name?: string | null;
}

/** PAS zone number -> the amplifier's zone name (zone 4 -> ZONE04). */
export function ampZoneName(zoneNumber: string, override?: string | null): string {
  if (override && override.trim()) return override.trim();
  const n = parseInt(String(zoneNumber).trim(), 10);
  return Number.isFinite(n) ? `ZONE${String(n).padStart(2, '0')}` : '';
}

export type TabType = 'announcements' | 'users' | 'zones' | 'tts' | 'health' | 'settings';
