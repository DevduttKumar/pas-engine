'use client';

import React, { useState, useEffect } from 'react';
import PasswordInput from '@/components/PasswordInput';
import {
  changePassword,
  fetchAlertSettings,
  updateAlertSettings,
  sendTestSnmp,
  fetchIvrNumber,
  updateIvrNumber,
  fetchNtpSettings,
  updateNtpServer,
  fetchNetworkSettings,
  updateNetworkAddress,
  NtpSettings,
  NetworkSettings,
  AlertSettingsUpdate,
} from '@/lib/api';

interface SettingsPanelProps {
  user: { username: string; role: string; client_id: number } | null;
  isDarkMode?: boolean;
  onLogout: () => void;
}

type InlineMsg = { text: string; type: 'success' | 'error' | 'info' } | null;

type SettingsTab = 'profile' | 'alerts' | 'ivr' | 'ntp' | 'network';

const TABS: { id: SettingsTab; label: string; icon: string; description: string }[] = [
  { id: 'profile', label: 'Profile', icon: 'person', description: 'Account and password' },
  { id: 'alerts', label: 'Alerts', icon: 'notifications_active', description: 'SNMP traps' },
  { id: 'ivr', label: 'IVR Number', icon: 'dialpad', description: 'Dial-in configuration' },
  { id: 'ntp', label: 'Time Sync', icon: 'schedule', description: 'NTP master clock' },
  { id: 'network', label: 'Network', icon: 'lan', description: 'Device IP address' },
];

export default function SettingsPanel({ user, isDarkMode = false, onLogout }: SettingsPanelProps) {
  const [activeTab, setActiveTab] = useState<SettingsTab>('profile');

  // ---- Shared style helpers -------------------------------------------------
  const inputCls = `w-full h-10 px-3 rounded border focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] outline-none transition-all ${
    isDarkMode ? 'bg-gray-900 border-gray-600 text-white' : 'bg-white border-slate-200 text-slate-900'
  }`;
  const labelCls = `text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`;
  const cardCls = `rounded-xl border shadow-sm ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-slate-200'}`;
  const cardHeadBorder = isDarkMode ? 'border-gray-700' : 'border-slate-100';

  const InlineBanner = ({ msg }: { msg: InlineMsg }) => {
    if (!msg) return null;
    // Drive colours from the app's isDarkMode prop, NOT Tailwind's `dark:` variant. With no
    // tailwind.config, `dark:` follows the OS prefers-color-scheme, which is independent of
    // this app's theme toggle — so on a dark-OS machine viewing the light UI, `dark:`
    // fired and painted light-green text on a green tint (unreadable). This matches the
    // rest of the codebase (and MessageToast), which switch on isDarkMode.
    const styles =
      msg.type === 'success'
        ? (isDarkMode ? 'bg-green-900/30 border-green-700 text-green-200' : 'bg-green-50 border-green-200 text-green-800')
        : msg.type === 'error'
        ? (isDarkMode ? 'bg-red-900/30 border-red-700 text-red-200' : 'bg-red-50 border-red-200 text-red-800')
        : (isDarkMode ? 'bg-blue-900/30 border-blue-700 text-blue-200' : 'bg-blue-50 border-blue-200 text-blue-800');
    return <div className={`border px-4 py-3 rounded text-sm ${styles}`}>{msg.text}</div>;
  };

  const Toggle = ({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) => (
    <button
      type="button"
      onClick={() => onChange(!on)}
      className={`relative inline-flex h-6 w-11 flex-shrink-0 items-center rounded-full transition-colors ${
        on ? 'bg-[#0F52BA]' : isDarkMode ? 'bg-gray-600' : 'bg-slate-300'
      }`}
    >
      <span className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${on ? 'translate-x-6' : 'translate-x-1'}`} />
    </button>
  );

  // ---- Profile / password (existing behaviour) ------------------------------
  const [profile, setProfile] = useState({
    name: user?.username || '',
    email: '',
    currentPassword: '',
    newPassword: '',
    confirmPassword: '',
  });
  const [isUpdating, setIsUpdating] = useState(false);
  const [profileMsg, setProfileMsg] = useState<InlineMsg>(null);

  const handleProfileUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsUpdating(true);
    setProfileMsg(null);

    if (profile.currentPassword || profile.newPassword || profile.confirmPassword) {
      if (!profile.currentPassword) { setProfileMsg({ text: 'Current password is required', type: 'error' }); setIsUpdating(false); return; }
      if (!profile.newPassword) { setProfileMsg({ text: 'New password is required', type: 'error' }); setIsUpdating(false); return; }
      if (profile.newPassword !== profile.confirmPassword) { setProfileMsg({ text: 'New passwords do not match', type: 'error' }); setIsUpdating(false); return; }
      if (profile.newPassword.length < 6) { setProfileMsg({ text: 'New password must be at least 6 characters', type: 'error' }); setIsUpdating(false); return; }

      try {
        const data = await changePassword(user?.username || '', profile.currentPassword, profile.newPassword);
        if (data.detail) throw new Error(data.detail || 'Failed to update password');
        setProfileMsg({ text: 'Password updated successfully!', type: 'success' });
        setProfile({ ...profile, currentPassword: '', newPassword: '', confirmPassword: '' });
      } catch (error: any) {
        setProfileMsg({ text: error.message || 'Failed to update password', type: 'error' });
      } finally {
        setIsUpdating(false);
      }
    } else {
      setTimeout(() => { setIsUpdating(false); setProfileMsg({ text: 'Profile updated successfully!', type: 'success' }); }, 600);
    }
  };

  // ---- Alerts configuration -------------------------------------------------
  const [alertForm, setAlertForm] = useState({
    snmp_enabled: false,
    snmp_nms_host: '',
    snmp_nms_port: '162',
    snmp_version: 'v2c',
    snmp_community: 'public',
  });
  const [savingAlerts, setSavingAlerts] = useState(false);
  const [testingSnmp, setTestingSnmp] = useState(false);
  const [alertMsg, setAlertMsg] = useState<InlineMsg>(null);

  // ---- IVR dial-in number ---------------------------------------------------
  const [ivrNumber, setIvrNumber] = useState('');
  const [savingIvr, setSavingIvr] = useState(false);
  const [ivrMsg, setIvrMsg] = useState<InlineMsg>(null);

  // ---- NTP time synchronization ---------------------------------------------
  const [ntpServer, setNtpServer] = useState('');
  const [ntpStatus, setNtpStatus] = useState<NtpSettings | null>(null);
  const [savingNtp, setSavingNtp] = useState(false);
  const [ntpMsg, setNtpMsg] = useState<InlineMsg>(null);

  // ---- Network / device IP address ------------------------------------------
  const [net, setNet] = useState<NetworkSettings | null>(null);
  const [netForm, setNetForm] = useState({ address: '', netmask: '255.255.255.0', gateway: '' });
  const [savingNet, setSavingNet] = useState(false);
  const [netMsg, setNetMsg] = useState<InlineMsg>(null);
  // Address we just applied — shown as a "moved to the new address" link, since this tab
  // (on the OLD address) can no longer reach the Pi after the change.
  const [appliedAddr, setAppliedAddr] = useState<string | null>(null);

  const loadNetwork = async () => {
    try {
      const n = await fetchNetworkSettings();
      setNet(n);
      // If this tab can reach the Pi again, we're still on the old address (the change
      // never took) — clear the "moved to the new address" prompt.
      if (n?.available) setAppliedAddr(null);
    } catch {
      setNetMsg({ text: 'Could not read the network configuration', type: 'error' });
    }
  };

  // Load alert settings + IVR number + NTP on mount
  useEffect(() => {
    (async () => {
      try {
        const [a, ivr, ntp] = await Promise.all([fetchAlertSettings(), fetchIvrNumber(), fetchNtpSettings()]);
        if (a) {
          setAlertForm({
            snmp_enabled: a.snmp_enabled,
            snmp_nms_host: a.snmp_nms_host || '',
            snmp_nms_port: String(a.snmp_nms_port || '162'),
            snmp_version: a.snmp_version || 'v2c',
            snmp_community: a.snmp_community || 'public',
          });
        }
        if (ivr) setIvrNumber(ivr);
        if (ntp) { setNtpStatus(ntp); setNtpServer(ntp.server || ''); }
      } catch {
        setAlertMsg({ text: 'Could not load alert settings (are you logged in?)', type: 'error' });
      }
      // Separate from the batch above: the IP daemon is a different process and may be
      // down without that saying anything about the rest of Settings.
      loadNetwork();
    })();
  }, []);

  const setAF = (patch: Partial<typeof alertForm>) => setAlertForm((f) => ({ ...f, ...patch }));

  const handleSaveAlerts = async () => {
    setSavingAlerts(true);
    setAlertMsg(null);
    const updates: AlertSettingsUpdate = {
      snmp_enabled: alertForm.snmp_enabled,
      snmp_nms_host: alertForm.snmp_nms_host,
      snmp_nms_port: Number(alertForm.snmp_nms_port) || 162,
      snmp_version: alertForm.snmp_version,
      snmp_community: alertForm.snmp_community,
    };

    try {
      const result = await updateAlertSettings(updates);
      if (result) {
        setAlertMsg({ text: 'Alert settings saved', type: 'success' });
      } else {
        setAlertMsg({ text: 'Failed to save alert settings', type: 'error' });
      }
    } catch {
      setAlertMsg({ text: 'Failed to save alert settings', type: 'error' });
    } finally {
      setSavingAlerts(false);
    }
  };

  const handleTestSnmp = async () => {
    setTestingSnmp(true);
    setAlertMsg(null);
    try {
      const r = await sendTestSnmp();
      setAlertMsg({ text: r.message, type: r.status === 'success' ? 'success' : 'error' });
    } catch {
      setAlertMsg({ text: 'Failed to send test trap', type: 'error' });
    } finally {
      setTestingSnmp(false);
    }
  };

  const handleSaveIvr = async () => {
    if (!/^\d{2,7}$/.test(ivrNumber.trim())) {
      setIvrMsg({ text: 'Enter a number with 2–7 digits (0–9 only)', type: 'error' });
      return;
    }
    setSavingIvr(true);
    setIvrMsg(null);
    try {
      const r = await updateIvrNumber(ivrNumber.trim());
      if (r.status === 'success') {
        setIvrMsg({ text: r.message || 'Dial-in number updated', type: r.reloaded ? 'success' : 'info' });
      } else {
        setIvrMsg({ text: r.detail || r.message || 'Failed to update dial-in number', type: 'error' });
      }
    } catch {
      setIvrMsg({ text: 'Failed to update dial-in number', type: 'error' });
    } finally {
      setSavingIvr(false);
    }
  };

  const handleSaveNtp = async () => {
    const server = ntpServer.trim();
    if (!server) {
      setNtpMsg({ text: 'Enter the NTP server IP or hostname', type: 'error' });
      return;
    }
    setSavingNtp(true);
    setNtpMsg(null);
    try {
      const r = await updateNtpServer(server);
      if (r.status === 'success') {
        setNtpMsg({ text: r.message || 'Time source saved', type: r.applied ? 'success' : 'info' });
        const fresh = await fetchNtpSettings();
        if (fresh) setNtpStatus(fresh);
      } else {
        setNtpMsg({ text: r.detail || r.message || 'Failed to set time source', type: 'error' });
      }
    } catch {
      setNtpMsg({ text: 'Failed to set time source', type: 'error' });
    } finally {
      setSavingNtp(false);
    }
  };

  const handleApplyIp = async () => {
    const { address, netmask, gateway } = netForm;
    if (!address.trim() || !netmask.trim() || !gateway.trim()) {
      setNetMsg({ text: 'Address, netmask and gateway are all required', type: 'error' });
      return;
    }
    // Applying moves the dashboard itself to a new address, so make the operator say yes
    // to that in as many words — otherwise the page going unresponsive reads as a crash.
    const ok = window.confirm(
      `Change this device's address to ${address.trim()}?\n\n` +
        `The change is applied and made permanent immediately. This dashboard will stop ` +
        `responding at its current address and reopen at http://${address.trim()}:3000, ` +
        `where you log in again.\n\nAny zone amplifier must be re-pointed at the new address afterwards.`
    );
    if (!ok) return;

    const newAddr = address.trim();
    // Open the new-address dashboard NOW, while we are still in the click's gesture
    // context (so the browser does not treat it as a blocked popup). It may show a brief
    // "can't connect" until the Pi finishes moving — that's expected; it settles in a few
    // seconds. The persistent link below is the fallback if the popup is blocked anyway.
    window.open(`http://${newAddr}:3000`, '_blank', 'noopener');
    setAppliedAddr(newAddr);

    setSavingNet(true);
    setNetMsg(null);
    try {
      const r = await updateNetworkAddress({
        address: newAddr,
        netmask: netmask.trim(),
        gateway: gateway.trim(),
      });
      if (r.status !== 'success') {
        // Server rejected it (bad gateway, duplicate, etc.) — the Pi did NOT move.
        setAppliedAddr(null);
        setNetMsg({ text: r.detail || r.message || 'Failed to apply the address', type: 'error' });
      }
    } catch {
      // Expected on success too: the address moved, so this request's response may never
      // arrive. The appliedAddr banner already tells the operator what to do next.
    } finally {
      setSavingNet(false);
      loadNetwork();
    }
  };

  const activeMeta = TABS.find((t) => t.id === activeTab)!;

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      {/* Header */}
      <div>
        <h2 className={`text-3xl font-black tracking-tight ${isDarkMode ? 'text-white' : 'text-slate-900'}`} style={{ fontFamily: 'Space Grotesk, sans-serif' }}>
          Settings
        </h2>
        <p className={`mt-1 ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
          Manage your account, alerts, and telephony configuration
        </p>
      </div>

      {/* Top tabs */}
      <div
        role="tablist"
        aria-label="Settings sections"
        className={`flex flex-wrap gap-1 p-1 rounded-xl border ${
          isDarkMode ? 'bg-gray-800/80 border-gray-700' : 'bg-slate-100 border-slate-200'
        }`}
      >
        {TABS.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => setActiveTab(tab.id)}
              className={`flex-1 min-w-[7.5rem] flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg text-sm font-semibold transition-all ${
                selected
                  ? 'bg-[#0F52BA] text-white shadow-sm'
                  : isDarkMode
                  ? 'text-gray-300 hover:bg-gray-700 hover:text-white'
                  : 'text-slate-600 hover:bg-white hover:text-slate-900'
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">{tab.icon}</span>
              <span className="truncate">{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Active tab card only */}
      {activeTab === 'profile' && (
        <div className={cardCls} role="tabpanel">
          <div className={`px-6 py-4 border-b ${cardHeadBorder}`}>
            <h3 className={`text-lg font-semibold flex items-center gap-2 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
              <span className="material-symbols-outlined text-[20px] text-[#0F52BA]">{activeMeta.icon}</span>
              Profile Configuration
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>Update your personal information and credentials</p>
          </div>

          <form onSubmit={handleProfileUpdate} className="p-6 space-y-5">
            <InlineBanner msg={profileMsg} />

            <div className="flex items-center gap-4 pb-6 border-b border-dashed border-gray-200 dark:border-gray-700">
              <div className="w-20 h-20 rounded-full bg-[#0F52BA] flex items-center justify-center text-white text-2xl font-bold">
                {user?.username?.charAt(0).toUpperCase() || 'A'}
              </div>
              <div>
                <h4 className={`font-semibold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>{user?.username}</h4>
                <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>{user?.role}</p>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className={labelCls}>Full Name</label>
                <input type="text" value={profile.name} onChange={(e) => setProfile({ ...profile, name: e.target.value })} className={inputCls} />
              </div>
              <div className="space-y-1.5">
                <label className={labelCls}>Email Address</label>
                <input type="email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} placeholder="admin@pasengine.com" className={inputCls} />
              </div>
            </div>

            <div className={`pt-4 border-t ${cardHeadBorder}`}>
              <h4 className={`text-sm font-semibold mb-4 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Change Password</h4>
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <label className={labelCls}>Current Password</label>
                  <PasswordInput isDarkMode={isDarkMode} value={profile.currentPassword} onChange={(e) => setProfile({ ...profile, currentPassword: e.target.value })} placeholder="Enter current password" className={inputCls} />
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <label className={labelCls}>New Password</label>
                    <PasswordInput isDarkMode={isDarkMode} value={profile.newPassword} onChange={(e) => setProfile({ ...profile, newPassword: e.target.value })} placeholder="Enter new password" className={inputCls} />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Confirm New Password</label>
                    <PasswordInput isDarkMode={isDarkMode} value={profile.confirmPassword} onChange={(e) => setProfile({ ...profile, confirmPassword: e.target.value })} placeholder="Confirm new password" className={inputCls} />
                  </div>
                </div>
              </div>
            </div>

            <div className={`flex items-center justify-end gap-3 pt-4 border-t ${cardHeadBorder}`}>
              <button type="button" onClick={onLogout} className={`px-4 py-2 rounded text-sm font-medium transition-colors ${isDarkMode ? 'text-red-400 hover:text-red-300' : 'text-red-600 hover:text-red-700'}`}>
                Sign Out
              </button>
              <button type="submit" disabled={isUpdating} className="px-6 py-2 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors flex items-center gap-2 disabled:opacity-50">
                {isUpdating ? (<><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />Updating...</>) : (<><span className="material-symbols-outlined text-[16px]">save</span>Update Profile</>)}
              </button>
            </div>
          </form>
        </div>
      )}

      {activeTab === 'alerts' && (
        <div className={cardCls} role="tabpanel">
          <div className={`px-6 py-4 border-b ${cardHeadBorder}`}>
            <h3 className={`text-lg font-semibold flex items-center gap-2 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
              <span className="material-symbols-outlined text-[20px] text-[#0F52BA]">notifications_active</span>
              SNMP Alerts
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>Send an SNMP trap to the station NMS when a service fails</p>
          </div>

          <div className="p-6 space-y-5">
            <InlineBanner msg={alertMsg} />

            <div className="flex items-center justify-between">
              <div>
                <h4 className={`text-sm font-semibold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>SNMP Traps (NMS)</h4>
                <p className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>Traps are sent only when enabled and an NMS host is set</p>
              </div>
              <Toggle on={alertForm.snmp_enabled} onChange={(v) => setAF({ snmp_enabled: v })} />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className={labelCls}>NMS Host / IP</label>
                <input type="text" value={alertForm.snmp_nms_host} onChange={(e) => setAF({ snmp_nms_host: e.target.value })} placeholder="192.168.102.50" className={inputCls} />
              </div>
              <div className="space-y-1.5">
                <label className={labelCls}>Trap Port</label>
                <input type="text" value={alertForm.snmp_nms_port} onChange={(e) => setAF({ snmp_nms_port: e.target.value })} placeholder="162" className={inputCls} />
              </div>
              <div className="space-y-1.5">
                <label className={labelCls}>SNMP Version</label>
                <select value={alertForm.snmp_version} onChange={(e) => setAF({ snmp_version: e.target.value })} className={inputCls}>
                  <option value="v2c">v2c (community)</option>
                  <option value="v3">v3 (auth/priv)</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <label className={labelCls}>Community String</label>
                <input type="text" value={alertForm.snmp_community} onChange={(e) => setAF({ snmp_community: e.target.value })} placeholder="public" className={inputCls} />
              </div>
            </div>

            <div className={`flex items-center justify-end gap-3 pt-4 border-t ${cardHeadBorder}`}>
              <button type="button" onClick={handleTestSnmp} disabled={testingSnmp} className={`px-4 py-2 rounded text-sm font-medium border transition-colors disabled:opacity-50 flex items-center gap-2 ${isDarkMode ? 'border-gray-600 text-gray-200 hover:bg-gray-700' : 'border-slate-200 text-slate-700 hover:bg-slate-50'}`}>
                {testingSnmp ? (<><span className="w-4 h-4 border-2 border-current/30 border-t-current rounded-full animate-spin" />Sending...</>) : (<><span className="material-symbols-outlined text-[16px]">outgoing_mail</span>Send Test Trap</>)}
              </button>
              <button type="button" onClick={handleSaveAlerts} disabled={savingAlerts} className="px-6 py-2 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors flex items-center gap-2 disabled:opacity-50">
                {savingAlerts ? (<><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />Saving...</>) : (<><span className="material-symbols-outlined text-[16px]">save</span>Save Alert Settings</>)}
              </button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'ivr' && (
        <div className={cardCls} role="tabpanel">
          <div className={`px-6 py-4 border-b ${cardHeadBorder}`}>
            <h3 className={`text-lg font-semibold flex items-center gap-2 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
              <span className="material-symbols-outlined text-[20px] text-[#0F52BA]">dialpad</span>
              IVR Dial-in Number
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>The number officers dial to reach the announcement IVR</p>
          </div>

          <div className="p-6 space-y-5">
            <InlineBanner msg={ivrMsg} />
            <div className="flex flex-col sm:flex-row sm:items-end gap-4">
              <div className="space-y-1.5 flex-1">
                <label className={labelCls}>Dial-in Number</label>
                <input type="text" inputMode="numeric" value={ivrNumber} onChange={(e) => setIvrNumber(e.target.value.replace(/[^\d]/g, ''))} placeholder="9090" className={inputCls} />
              </div>
              <button type="button" onClick={handleSaveIvr} disabled={savingIvr} className="px-6 h-10 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors flex items-center justify-center gap-2 disabled:opacity-50">
                {savingIvr ? (<><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />Applying...</>) : (<><span className="material-symbols-outlined text-[16px]">save</span>Update &amp; Reload</>)}
              </button>
            </div>
            <p className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
              Saving rewrites the FreeSWITCH dialplan and reloads it live. Existing calls are unaffected; new calls use the new number immediately.
            </p>
          </div>
        </div>
      )}

      {activeTab === 'ntp' && (
        <div className={cardCls} role="tabpanel">
          <div className={`px-6 py-4 border-b ${cardHeadBorder}`}>
            <h3 className={`text-lg font-semibold flex items-center gap-2 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
              <span className="material-symbols-outlined text-[20px] text-[#0F52BA]">schedule</span>
              Time Synchronization (NTP)
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>Sync the system clock to the station master clock</p>
          </div>

          <div className="p-6 space-y-5">
            <InlineBanner msg={ntpMsg} />

            {ntpStatus && (
              <div className={`flex flex-wrap items-center gap-x-6 gap-y-2 text-sm ${isDarkMode ? 'text-gray-300' : 'text-slate-600'}`}>
                <span className="flex items-center gap-2">
                  <span className={`w-2 h-2 rounded-full ${ntpStatus.synchronized ? 'bg-green-500' : 'bg-amber-500'}`} />
                  {ntpStatus.synchronized ? 'Clock synchronized' : 'Not yet synchronized'}
                </span>
                <span>NTP service: <span className="font-semibold">{ntpStatus.ntp_enabled ? 'on' : 'off'}</span></span>
                {ntpStatus.timezone && <span>Timezone: <span className="font-semibold">{ntpStatus.timezone}</span></span>}
              </div>
            )}

            <div className="flex flex-col sm:flex-row sm:items-end gap-4">
              <div className="space-y-1.5 flex-1">
                <label className={labelCls}>NTP Server (master clock IP or hostname)</label>
                <input type="text" value={ntpServer} onChange={(e) => setNtpServer(e.target.value)} placeholder="192.168.102.1" className={inputCls} />
              </div>
              <button type="button" onClick={handleSaveNtp} disabled={savingNtp} className="px-6 h-10 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors flex items-center justify-center gap-2 disabled:opacity-50">
                {savingNtp ? (<><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />Applying...</>) : (<><span className="material-symbols-outlined text-[16px]">save</span>Apply</>)}
              </button>
            </div>
            <p className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
              Requires the one-time <span className="font-mono">pas-set-ntp.sh</span> helper + sudoers grant on the device (see deploy notes). It may take a minute for the clock to report as synchronized.
            </p>
          </div>
        </div>
      )}

      {activeTab === 'network' && (
        <div className={cardCls} role="tabpanel">
          <div className={`px-6 py-4 border-b ${cardHeadBorder}`}>
            <h3 className={`text-lg font-semibold flex items-center gap-2 ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
              <span className="material-symbols-outlined text-[20px] text-[#0F52BA]">lan</span>
              Device IP Address
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
              The static address this unit answers to on the station network
            </p>
          </div>

          <div className="p-6 space-y-5">
            <InlineBanner msg={netMsg} />

            {/* After Apply: this tab (old address) can't reach the Pi anymore. The change
                is already permanent; point the operator at the new address to log in. */}
            {appliedAddr && (
              <div className={`border px-4 py-4 rounded space-y-2 ${isDarkMode ? 'bg-blue-900/30 border-blue-700' : 'bg-blue-50 border-blue-300'}`}>
                <p className={`text-sm font-semibold ${isDarkMode ? 'text-blue-100' : 'text-blue-900'}`}>
                  Address changed to {appliedAddr}
                </p>
                <p className={`text-sm ${isDarkMode ? 'text-blue-200' : 'text-blue-800'}`}>
                  This dashboard has moved to the new address and the change is permanent.
                  A new tab should have opened there; if not, use the link below to log in again.
                </p>
                <a
                  href={`http://${appliedAddr}:3000`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-2 px-4 h-10 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors"
                >
                  <span className="material-symbols-outlined text-[16px]">open_in_new</span>
                  Open http://{appliedAddr}:3000
                </a>
              </div>
            )}

            {net && !net.available && !appliedAddr && (
              <div className={`border px-4 py-3 rounded text-sm ${isDarkMode ? 'bg-amber-900/30 border-amber-700 text-amber-200' : 'bg-amber-50 border-amber-200 text-amber-800'}`}>
                {net.message || 'The IP configuration service is not reachable.'}
              </div>
            )}

            {/* Current state */}
            {net?.available && (
              <div className={`flex flex-wrap items-center gap-x-6 gap-y-2 text-sm ${isDarkMode ? 'text-gray-300' : 'text-slate-600'}`}>
                <span>Interface: <span className="font-semibold font-mono">{net.iface || '—'}</span></span>
                <span>Address: <span className="font-semibold font-mono">{net.address || '—'}</span></span>
                <span>Gateway: <span className="font-semibold font-mono">{net.gateway || '—'}</span></span>
                <span>Mode: <span className="font-semibold">{net.method === 'manual' ? 'static' : net.method || '—'}</span></span>
              </div>
            )}

            {/* Change the address (dashboard-native — no external tool). */}
            {net?.available && (
              <div className={`pt-4 border-t ${cardHeadBorder} space-y-4`}>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div className="space-y-1.5">
                    <label className={labelCls}>IP Address</label>
                    <input type="text" value={netForm.address} onChange={(e) => setNetForm({ ...netForm, address: e.target.value })} placeholder="192.168.1.50" className={inputCls} />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Subnet Mask</label>
                    <input type="text" value={netForm.netmask} onChange={(e) => setNetForm({ ...netForm, netmask: e.target.value })} placeholder="255.255.255.0" className={inputCls} />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Gateway</label>
                    <input type="text" value={netForm.gateway} onChange={(e) => setNetForm({ ...netForm, gateway: e.target.value })} placeholder="192.168.1.1" className={inputCls} />
                  </div>
                </div>

                <div className="flex justify-end">
                  <button type="button" onClick={handleApplyIp} disabled={savingNet || !net?.available} className="px-6 h-10 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white rounded text-sm font-medium transition-colors flex items-center justify-center gap-2 disabled:opacity-50">
                    {savingNet ? (<><span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />Applying...</>) : (<><span className="material-symbols-outlined text-[16px]">swap_horiz</span>Apply Address</>)}
                  </button>
                </div>

                <p className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
                  Applying takes effect immediately and is made permanent — <span className="font-semibold">this dashboard will move with it</span>,
                  reopening at the new address where you log in again. Double-check the address, netmask and gateway before applying.
                  <span className="font-semibold"> Any zone amplifier must be re-pointed at the new address afterwards.</span>
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
