'use client';

import React, { useState, useEffect } from 'react';
import { ZoneFormValues, ampZoneName } from '@/types';

interface AddZoneModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (values: ZoneFormValues) => Promise<boolean>;
  isDarkMode?: boolean;
}

const MULTICAST_RE = /^2(2[4-9]|3[0-9])\.\d{1,3}\.\d{1,3}\.\d{1,3}$/;

export default function AddZoneModal({ isOpen, onClose, onSubmit, isDarkMode = false }: AddZoneModalProps) {
  const [zoneName, setZoneName] = useState('');
  const [zoneNumber, setZoneNumber] = useState('');
  const [ipAddress, setIpAddress] = useState('');
  const [rtpPort, setRtpPort] = useState('5009');
  const [ampUser, setAmpUser] = useState('PSB01');
  const [isActive, setIsActive] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');

  // Reset form when modal opens
  useEffect(() => {
    if (isOpen) {
      setZoneName('');
      setZoneNumber('');
      setIpAddress('');
      setRtpPort('5009');
      setAmpUser('PSB01');
      setIsActive(true);
      setError('');
    }
  }, [isOpen]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    // Validation
    if (!zoneName.trim()) {
      setError('Zone name is required');
      return;
    }
    if (!zoneNumber.trim()) {
      setError('Zone number is required');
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
      const success = await onSubmit({
        zone_number: zoneNumber.trim(),
        zone_name: zoneName.trim(),
        broadcast_mode: 'rtp_unicast',
        ip_address: ipAddress.trim(),
        rtp_port: parseInt(rtpPort, 10) || 5009,
        amp_source_name: ampUser.trim() || 'PSB01',
        rtp_sender: 'auto',
      });
      if (success) {
        onClose();
      } else {
        setError('Failed to create zone. Please try again.');
      }
    } catch (err) {
      setError('An error occurred. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleBackdropClick = (e: React.MouseEvent) => {
    if (e.target === e.currentTarget) {
      onClose();
    }
  };

  if (!isOpen) return null;

  return (
    <div 
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      onClick={handleBackdropClick}
    >
      {/* Backdrop */}
      <div className="fixed inset-0 bg-slate-900/40 dark:bg-slate-950/60 backdrop-blur-sm transition-opacity" />
      
      {/* Modal */}
      <div className={`relative w-full max-w-[480px] max-h-[90vh] overflow-y-auto shadow-2xl rounded border flex flex-col ${
        isDarkMode 
          ? 'bg-gray-800 border-gray-700' 
          : 'bg-white border-slate-200'
      }`}>
        {/* Header */}
        <div className={`px-6 py-4 border-b flex items-center justify-between ${
          isDarkMode ? 'border-gray-700 bg-gray-800' : 'border-slate-100 bg-white'
        }`}>
          <h2 
            className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}
            style={{ fontFamily: 'Space Grotesk, sans-serif' }}
          >
            Add PA Zone
          </h2>
          <button
            onClick={onClose}
            className={`transition-colors ${
              isDarkMode 
                ? 'text-gray-400 hover:text-white' 
                : 'text-slate-400 hover:text-slate-600'
            }`}
          >
            <span className="material-symbols-outlined">close</span>
          </button>
        </div>

        {/* Body */}
        <form onSubmit={handleSubmit} className={`p-6 space-y-5 ${
          isDarkMode ? 'bg-gray-800' : 'bg-white'
        }`}>
          {/* Error Message */}
          {error && (
            <div className={`border px-4 py-3 rounded text-sm flex items-start gap-2 ${isDarkMode ? 'bg-red-900/30 border-red-700 text-red-200' : 'bg-red-50 border-red-200 text-red-800'}`}>
              <span className="material-symbols-outlined text-[18px] mt-0.5">error</span>
              <span>{error}</span>
            </div>
          )}

          {/* Zone Name */}
          <div className="space-y-1.5">
            <label 
              className={`text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              Zone Name
            </label>
            <input
              type="text"
              value={zoneName}
              onChange={(e) => setZoneName(e.target.value)}
              placeholder="e.g. Main Lobby East"
              className={`w-full px-3 py-2 border rounded focus:ring-1 focus:ring-[#0F52BA] focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 ${
                isDarkMode 
                  ? 'bg-gray-900 border-gray-600 text-white' 
                  : 'bg-white border-slate-300 text-slate-900'
              }`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              autoFocus
            />
          </div>

          {/* Zone Number */}
          <div className="space-y-1.5">
            <label 
              className={`text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              Zone Number
            </label>
            <input
              type="text"
              value={zoneNumber}
              onChange={(e) => setZoneNumber(e.target.value.replace(/\D/g, ''))}
              inputMode="numeric"
              placeholder="e.g. 4 for an amplifier named ZONE04"
              className={`w-full px-3 py-2 border rounded focus:ring-1 focus:ring-[#0F52BA] focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 font-mono ${
                isDarkMode 
                  ? 'bg-gray-900 border-gray-600 text-white' 
                  : 'bg-white border-slate-300 text-slate-900'
              }`}
              style={{ fontFamily: 'JetBrains Mono, monospace' }}
            />
            <p className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-500'}`}>
              The number users dial to reach this zone — and it must match the amplifier’s
              own zone number. Read <span className="font-mono">NAME</span> from the amp’s{' '}
              <span className="font-mono">config.xml</span>: <span className="font-mono">ZONE04</span> →
              enter <span className="font-mono">4</span>.
              {ampZoneName(zoneNumber) && (
                <> Amplifier will be addressed as{' '}
                  <span className="font-mono">{ampZoneName(zoneNumber)}</span>.</>
              )}
            </p>
          </div>

          {/* Destination: the zone's amplifier (announcements stream to it as RTP) */}
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-2 space-y-1.5">
              <label
                className={`text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                Amplifier IP <span className="text-red-500">*</span>
              </label>
              <input
                type="text"
                value={ipAddress}
                onChange={(e) => setIpAddress(e.target.value)}
                placeholder="e.g. 192.168.1.50"
                className={`w-full px-3 py-2 border rounded focus:ring-1 focus:ring-[#0F52BA] focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 font-mono ${
                  isDarkMode
                    ? 'bg-gray-900 border-gray-600 text-white'
                    : 'bg-white border-slate-300 text-slate-900'
                }`}
                style={{ fontFamily: 'JetBrains Mono, monospace' }}
              />
            </div>
            <div className="space-y-1.5">
              <label
                className={`text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                Port
              </label>
              <input
                type="text"
                value={rtpPort}
                onChange={(e) => setRtpPort(e.target.value)}
                placeholder="5009"
                className={`w-full px-3 py-2 border rounded focus:ring-1 focus:ring-[#0F52BA] focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 font-mono ${
                  isDarkMode
                    ? 'bg-gray-900 border-gray-600 text-white'
                    : 'bg-white border-slate-300 text-slate-900'
                }`}
                style={{ fontFamily: 'JetBrains Mono, monospace' }}
              />
            </div>
          </div>
          <p className={`text-xs -mt-2 ${isDarkMode ? 'text-gray-500' : 'text-slate-500'}`}>
            Announcements stream to the amplifier’s own receiver at this address.
            Port 5009 is the amp’s audio port — leave it unless the unit differs.
          </p>

          {/* Amp identity: the user slot we sign requests with */}
          <div className="space-y-1.5">
            <label
              className={`text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              User Name <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={ampUser}
              onChange={(e) => setAmpUser(e.target.value)}
              placeholder="PSB01"
              className={`w-full px-3 py-2 border rounded focus:ring-1 focus:ring-[#0F52BA] focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 font-mono ${
                isDarkMode
                  ? 'bg-gray-900 border-gray-600 text-white'
                  : 'bg-white border-slate-300 text-slate-900'
              }`}
              style={{ fontFamily: 'JetBrains Mono, monospace' }}
            />
            <p className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-500'}`}>
              The source slot on the amplifier (from its <span className="font-mono">config.xml</span>) —
              usually <span className="font-mono">PSB01</span>. Broadcasts are sent as{' '}
              <span className="font-mono">[{ampUser || 'PSB01'}]</span> /{' '}
              <span className="font-mono">[{ampZoneName(zoneNumber) || '—'}]</span>.
            </p>
          </div>

          {/* Active Toggle */}
          <div className={`flex items-center justify-between p-4 rounded border ${
            isDarkMode 
              ? 'bg-gray-900/50 border-gray-700' 
              : 'bg-slate-50 border-slate-100'
          }`}>
            <div className="space-y-0.5">
              <p className={`text-sm font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
                Zone Active
              </p>
              <p className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
                Enable broadcasting to this zone immediately.
              </p>
            </div>
            <label className="relative inline-flex items-center cursor-pointer">
              <input 
                type="checkbox" 
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                className="sr-only peer"
              />
              <div className={`w-11 h-6 rounded-full peer peer-checked:after:translate-x-full after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all ${
                isActive 
                  ? 'bg-[#0F52BA]' 
                  : isDarkMode ? 'bg-gray-600' : 'bg-slate-300'
              }`}></div>
            </label>
          </div>
        </form>

        {/* Footer */}
        <div className={`px-6 py-4 border-t flex items-center justify-end gap-3 ${
          isDarkMode ? 'bg-gray-900/50 border-gray-700' : 'bg-slate-50 border-slate-100'
        }`}>
          <button
            type="button"
            onClick={onClose}
            className={`px-4 py-2 text-sm font-semibold transition-colors ${
              isDarkMode 
                ? 'text-gray-400 hover:text-white' 
                : 'text-slate-600 hover:text-slate-900'
            }`}
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={isSubmitting}
            className="px-6 py-2 text-sm font-semibold bg-[#0F52BA] text-white hover:bg-[#0A3d8F] rounded shadow-sm transition-all flex items-center gap-2 disabled:opacity-50"
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            {isSubmitting ? (
              <>
                <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Saving...
              </>
            ) : (
              <>
                <span className="material-symbols-outlined text-[16px]">check</span>
                Save Zone
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
