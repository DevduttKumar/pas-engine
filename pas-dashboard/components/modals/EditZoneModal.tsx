'use client';

import React, { useState, useEffect } from 'react';
import { Zone, ZoneFormValues, ampZoneName } from '@/types';
import { testZoneAmp } from '@/lib/api';

interface EditZoneModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (id: number, values: ZoneFormValues) => Promise<boolean>;
  zone: Zone | null;
  isDarkMode?: boolean;
}

const MULTICAST_RE = /^2(2[4-9]|3[0-9])\.\d{1,3}\.\d{1,3}\.\d{1,3}$/;

export default function EditZoneModal({ isOpen, onClose, onSubmit, zone, isDarkMode = false }: EditZoneModalProps) {
  const [zoneNumber, setZoneNumber] = useState('');
  const [zoneName, setZoneName] = useState('');
  const [ipAddress, setIpAddress] = useState('');
  const [rtpPort, setRtpPort] = useState('5009');
  const [ampUser, setAmpUser] = useState('PSB01');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  // Reset form when zone changes
  useEffect(() => {
    if (zone) {
      setZoneNumber(zone.zone_number);
      setZoneName(zone.zone_name);
      setIpAddress(zone.ip_address || '');
      setRtpPort(String(zone.rtp_port || 5009));
      setAmpUser(zone.amp_source_name || 'PSB01');
    }
    setError('');
    setTestResult(null);
  }, [zone, isOpen]);

  // The name the amplifier is addressed by — derived from the zone number so a
  // caller dialling zone 4 reaches the amp named ZONE04.
  const derivedAmpZone = ampZoneName(zoneNumber, zone?.amp_zone_name);

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await testZoneAmp(zone!.zone_number);
      setTestResult({ ok: !!res.ok, message: res.message || 'No response' });
    } catch {
      setTestResult({ ok: false, message: 'Could not reach the API' });
    } finally {
      setTesting(false);
    }
  };

  if (!isOpen || !zone) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    if (!zoneNumber.trim() || !zoneName.trim()) {
      setError('Zone number and name are required');
      return;
    }
    if (!/^\d{1,10}$/.test(zoneNumber.trim())) {
      setError('Zone number must be numeric and match the amplifier’s zone number (ZONE04 → 4)');
      return;
    }
    if (!/^[A-Za-z0-9_-]{1,32}$/.test(ampUser.trim())) {
      setError('User name may only contain letters, digits, - and _');
      return;
    }
    if (!ipAddress.trim()) {
      setError('Amplifier IP is required');
      return;
    }
    if (MULTICAST_RE.test(ipAddress.trim())) {
      setError('That is a multicast group address — enter the amplifier’s own IP');
      return;
    }
    const port = parseInt(rtpPort, 10);
    if (!port || port < 1 || port > 65535) {
      setError('RTP port must be between 1 and 65535');
      return;
    }

    setIsSubmitting(true);
    try {
      const success = await onSubmit(zone.id, {
        zone_number: zoneNumber.trim(),
        zone_name: zoneName.trim(),
        broadcast_mode: 'rtp_unicast',
        ip_address: ipAddress.trim(),
        rtp_port: parseInt(rtpPort, 10) || 5009,
        rtp_sender: 'auto',
        amp_source_name: ampUser.trim() || 'PSB01',
      });
      if (success) {
        onClose();
      } else {
        setError('Failed to update zone');
      }
    } catch (err) {
      setError('An error occurred');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* Backdrop */}
      <div 
        className="absolute inset-0 bg-black/50 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />
      
      {/* Modal */}
      <div className={`relative w-full max-w-md max-h-[90vh] overflow-y-auto rounded-lg shadow-xl ${
        isDarkMode ? 'bg-gray-800 border border-gray-700' : 'bg-white'
      }`}>
        {/* Header */}
        <div className={`flex items-center justify-between px-6 py-4 border-b ${
          isDarkMode ? 'border-gray-700' : 'border-gray-200'
        }`}>
          <div>
            <h3 className={`text-lg font-semibold ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>
              Edit Zone
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
              Update zone details
            </p>
          </div>
          <button
            onClick={onClose}
            className={`p-1 rounded transition-colors ${
              isDarkMode ? 'text-gray-400 hover:text-white' : 'text-gray-500 hover:text-gray-700'
            }`}
          >
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {error && (
            <div className="p-3 rounded bg-red-50 border border-red-200 text-red-600 text-sm">
              {error}
            </div>
          )}

          {/* Zone ID Display */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              Zone ID
            </label>
            <input
              type="text"
              value={`#${zone.id}`}
              disabled
              className={`block w-full px-3 py-2 border rounded text-sm bg-gray-100 ${
                isDarkMode 
                  ? 'border-gray-600 text-gray-500' 
                  : 'border-gray-300 text-gray-500'
              }`}
            />
          </div>

          {/* Zone Number Input */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              Zone Number <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={zoneNumber}
              onChange={(e) => setZoneNumber(e.target.value.replace(/\D/g, ''))}
              inputMode="numeric"
              placeholder="e.g., 4 for an amplifier named ZONE04"
              className={`block w-full px-3 py-2 border rounded text-sm focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                isDarkMode 
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500'
                  : 'bg-white border-gray-300 text-gray-900'
              }`}
              required
            />
            <p className={`text-xs mt-1 ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>
              Numeric, and must match the amplifier’s own zone number — read{' '}
              <span className="font-mono">NAME</span> from its{' '}
              <span className="font-mono">config.xml</span>. Amplifier{' '}
              <span className="font-mono">ZONE04</span> → enter{' '}
              <span className="font-mono">4</span>, so dialling zone 4 reaches it.
              {derivedAmpZone && (
                <> Amplifier will be addressed as <span className="font-mono">{derivedAmpZone}</span>.</>
              )}
            </p>
          </div>

          {/* Zone Name Input */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              Zone Name <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={zoneName}
              onChange={(e) => setZoneName(e.target.value)}
              placeholder="e.g., Platform 1, Main Hall"
              className={`block w-full px-3 py-2 border rounded text-sm focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                isDarkMode 
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500' 
                  : 'bg-white border-gray-300 text-gray-900'
              }`}
              required
            />
          </div>

          {/* Destination: the zone's amplifier (announcements stream to it as RTP) */}
          <div>
            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2">
                <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Amplifier IP <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  value={ipAddress}
                  onChange={(e) => setIpAddress(e.target.value)}
                  placeholder="e.g., 192.168.1.50"
                  className={`block w-full px-3 py-2 border rounded text-sm font-mono focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                    isDarkMode
                      ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500'
                      : 'bg-white border-gray-300 text-gray-900'
                  }`}
                  required
                />
              </div>
              <div>
                <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Port
                </label>
                <input
                  type="text"
                  value={rtpPort}
                  onChange={(e) => setRtpPort(e.target.value)}
                  placeholder="5004"
                  className={`block w-full px-3 py-2 border rounded text-sm font-mono focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                    isDarkMode
                      ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500'
                      : 'bg-white border-gray-300 text-gray-900'
                  }`}
                />
              </div>
            </div>
            <p className={`text-xs mt-1 ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>
              Announcements stream to the amplifier’s own receiver. Port 5009 is the amp’s
              audio port — leave it unless the unit differs.
            </p>
          </div>

          {/* Amp identity: the user slot we sign requests with */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              User Name <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={ampUser}
              onChange={(e) => setAmpUser(e.target.value)}
              placeholder="PSB01"
              className={`block w-full px-3 py-2 border rounded text-sm font-mono focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                isDarkMode
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500'
                  : 'bg-white border-gray-300 text-gray-900'
              }`}
              required
            />
            <p className={`text-xs mt-1 ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>
              The source slot on the amplifier (its <span className="font-mono">config.xml</span>).
              Usually <span className="font-mono">PSB01</span>. Requests are sent as{' '}
              <span className="font-mono">[{ampUser || 'PSB01'}]</span> /{' '}
              <span className="font-mono">[{derivedAmpZone || '—'}]</span> — the zone name comes
              from the zone number above, so it must match the amplifier’s own name.
            </p>
          </div>

          {/* Connection test — catches a wrong name at commissioning, not mid-announcement */}
          <div className={`p-3 rounded border ${isDarkMode ? 'border-gray-700 bg-gray-700/40' : 'border-gray-200 bg-gray-50'}`}>
            <div className="flex items-center justify-between gap-3">
              <span className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-gray-600'}`}>
                Verify the amplifier accepts these settings
              </span>
              <button
                type="button"
                onClick={handleTest}
                disabled={testing}
                className={`px-3 py-1.5 text-sm font-medium rounded border transition-colors disabled:opacity-50 ${
                  isDarkMode
                    ? 'border-gray-600 text-gray-200 hover:bg-gray-600'
                    : 'border-gray-300 text-gray-700 hover:bg-gray-100'
                }`}
              >
                {testing ? 'Testing…' : 'Test connection'}
              </button>
            </div>
            {testResult && (
              <p className={`text-xs mt-2 ${testResult.ok ? 'text-green-600' : 'text-red-600'}`}>
                {testResult.ok ? '✓ ' : '✗ '}{testResult.message}
              </p>
            )}
            <p className={`text-[11px] mt-1 ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>
              Tests the saved settings — save first if you just changed them.
            </p>
          </div>

          {/* Status Display */}
          <div className={`p-3 rounded text-sm ${
            isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-50 text-gray-600'
          }`}>
            <span className="text-xs uppercase tracking-wide">Status: </span>
            <span className={`font-medium ${zone.is_active ? 'text-green-500' : 'text-gray-500'}`}>
              {zone.is_active ? 'Active' : 'Inactive'}
            </span>
            <p className="text-xs mt-1 opacity-75">
              Use the toggle switch on the zone card to change status
            </p>
          </div>

          {/* Actions */}
          <div className="flex justify-end gap-3 pt-4">
            <button
              type="button"
              onClick={onClose}
              className={`px-4 py-2 text-sm font-medium rounded transition-colors ${
                isDarkMode 
                  ? 'text-gray-300 hover:text-white hover:bg-gray-700' 
                  : 'text-gray-700 hover:text-gray-900 hover:bg-gray-100'
              }`}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-4 py-2 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-sm font-medium rounded transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {isSubmitting ? (
                <span className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-[16px] animate-spin">refresh</span>
                  Saving...
                </span>
              ) : (
                'Save Changes'
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
