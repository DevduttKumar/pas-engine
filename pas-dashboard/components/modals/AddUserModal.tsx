'use client';

import React, { useState, useEffect } from 'react';

interface AddUserModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (name: string, passkey: string) => Promise<boolean>;
  isDarkMode?: boolean;
}

// Generate random 4-digit PIN
function generateRandomPin(): string {
  return Math.floor(1000 + Math.random() * 9000).toString();
}

export default function AddUserModal({ isOpen, onClose, onSubmit, isDarkMode = false }: AddUserModalProps) {
  const [name, setName] = useState('');
  const [pin, setPin] = useState('');
  const [role, setRole] = useState('broadcaster');
  const [assignAllZones, setAssignAllZones] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');

  // Reset form when modal opens
  useEffect(() => {
    if (isOpen) {
      setName('');
      setPin(generateRandomPin());
      setRole('broadcaster');
      setAssignAllZones(true);
      setError('');
    }
  }, [isOpen]);

  const handleGeneratePin = () => {
    setPin(generateRandomPin());
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    // Validation
    if (!name.trim()) {
      setError('Full name is required');
      return;
    }
    // Exactly 4 — the IVR always collects 4 digits (pas_ivr.xml `play_and_get_digits 0 4`,
    // topped up by pas_get_remaining_pin), so a longer PIN can never be entered by an officer.
    if (!pin.match(/^\d{4}$/)) {
      setError('PIN must be exactly 4 digits');
      return;
    }

    setIsSubmitting(true);
    try {
      const success = await onSubmit(name.trim(), pin);
      if (success) {
        onClose();
      } else {
        setError('Failed to create user. Please try again.');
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
      <div className="fixed inset-0 bg-slate-900/50 backdrop-blur-[1px] transition-opacity" />
      
      {/* Modal */}
      <div className={`relative w-full max-w-[480px] rounded-md shadow-xl flex flex-col overflow-hidden border transform transition-all ${
        isDarkMode 
          ? 'bg-gray-800 border-gray-700' 
          : 'bg-white border-gray-200'
      }`}>
        {/* Header */}
        <div className={`px-6 py-5 border-b flex justify-between items-center ${
          isDarkMode ? 'border-gray-700 bg-gray-800' : 'border-gray-200 bg-white'
        }`}>
          <h2 
            className={`text-xl font-semibold tracking-tight ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
            style={{ fontFamily: 'Space Grotesk, sans-serif' }}
          >
            New User Provisioning
          </h2>
          <button
            onClick={onClose}
            className={`p-1 rounded flex items-center justify-center transition-colors ${
              isDarkMode 
                ? 'text-gray-400 hover:text-white hover:bg-gray-700' 
                : 'text-gray-500 hover:text-gray-900 hover:bg-gray-100'
            }`}
          >
            <span className="material-symbols-outlined text-[20px]">close</span>
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className={`p-6 flex flex-col gap-5 ${
          isDarkMode ? 'bg-gray-800' : 'bg-white'
        }`}>
          {/* Error Message */}
          {error && (
            <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded text-sm flex items-start gap-2">
              <span className="material-symbols-outlined text-[18px] mt-0.5">error</span>
              <span>{error}</span>
            </div>
          )}

          {/* Full Name Field */}
          <div className="flex flex-col gap-1.5">
            <label 
              htmlFor="fullname" 
              className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              Full Name
            </label>
            <input
              type="text"
              id="fullname"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Ramesh Kumar"
              className={`h-10 w-full rounded border px-3 py-2 text-sm placeholder:text-gray-400 focus:border-[#0F52BA] focus:ring-1 focus:ring-[#0F52BA] focus:outline-none transition-all ${
                isDarkMode 
                  ? 'bg-gray-900 border-gray-600 text-white' 
                  : 'bg-white border-gray-200 text-[#111827]'
              }`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              autoFocus
            />
          </div>

          {/* Access PIN Field */}
          <div className="flex flex-col gap-1.5">
            <div className="flex justify-between items-center">
              <label 
                htmlFor="pin" 
                className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                Access PIN <span className={`font-normal text-xs ml-1 ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>(4 digits)</span>
              </label>
              <button
                type="button"
                onClick={handleGeneratePin}
                className="text-xs font-medium text-[#0F52BA] hover:text-[#0A3d8F] flex items-center gap-1 transition-colors group"
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                <span className="material-symbols-outlined text-[14px] group-hover:rotate-180 transition-transform duration-300">autorenew</span>
                Generate Random
              </button>
            </div>
            <div className="relative">
              <input
                type="text"
                id="pin"
                value={pin}
                onChange={(e) => setPin(e.target.value.replace(/\D/g, '').slice(0, 4))}
                inputMode="numeric"
                maxLength={4}
                pattern="[0-9]*"
                className={`h-10 w-full rounded border pl-3 pr-10 py-2 text-sm tracking-widest focus:border-[#0F52BA] focus:ring-1 focus:ring-[#0F52BA] focus:outline-none transition-all ${
                  isDarkMode 
                    ? 'bg-gray-900 border-gray-600 text-white font-mono' 
                    : 'bg-white border-gray-200 text-[#111827] font-mono'
                }`}
                style={{ fontFamily: 'JetBrains Mono, monospace' }}
              />
              <div className={`absolute inset-y-0 right-0 flex items-center pr-3 pointer-events-none ${
                isDarkMode ? 'text-gray-500' : 'text-gray-400'
              }`}>
                <span className="material-symbols-outlined text-[18px]">lock</span>
              </div>
            </div>
          </div>

          {/* Role Selection */}
          <div className="flex flex-col gap-1.5">
            <label 
              htmlFor="role" 
              className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              System Role
            </label>
            <div className="relative">
              <select
                id="role"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className={`h-10 w-full appearance-none rounded border px-3 py-2 text-sm focus:border-[#0F52BA] focus:ring-1 focus:ring-[#0F52BA] focus:outline-none transition-all cursor-pointer ${
                  isDarkMode 
                    ? 'bg-gray-900 border-gray-600 text-white' 
                    : 'bg-white border-gray-200 text-[#111827]'
                }`}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                <option value="broadcaster">Broadcaster</option>
                <option value="admin">Administrator</option>
                <option value="readonly">Read Only</option>
              </select>
              <div className={`absolute inset-y-0 right-0 flex items-center pr-3 pointer-events-none ${
                isDarkMode ? 'text-gray-500' : 'text-gray-400'
              }`}>
                <span className="material-symbols-outlined text-[20px]">expand_more</span>
              </div>
            </div>
          </div>

          {/* Zone Assignment Checkbox */}
          <div className="flex flex-col gap-2 pt-2">
            <label className="flex items-start gap-3 cursor-pointer group">
              <div className="relative flex items-center">
                <input
                  type="checkbox"
                  checked={assignAllZones}
                  onChange={(e) => setAssignAllZones(e.target.checked)}
                  className="peer h-4 w-4 cursor-pointer appearance-none rounded border checked:border-[#0F52BA] checked:bg-[#0F52BA] transition-all"
                  style={{ borderColor: isDarkMode ? '#4B5563' : '#E5E7EB' }}
                />
                <span className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 text-white opacity-0 peer-checked:opacity-100 pointer-events-none">
                  <span className="material-symbols-outlined text-[14px] font-bold">check</span>
                </span>
              </div>
              <div className="flex flex-col">
                <span className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>
                  Assign to All Zones
                </span>
                <span className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                  User can broadcast to any sector immediately.
                </span>
              </div>
            </label>
          </div>
        </form>

        {/* Footer Actions */}
        <div className={`px-6 py-4 border-t flex justify-end items-center gap-3 ${
          isDarkMode ? 'bg-gray-900/50 border-gray-700' : 'bg-gray-50/80 border-gray-200'
        }`}>
          <button
            type="button"
            onClick={onClose}
            className={`h-9 px-4 rounded border text-sm font-medium uppercase tracking-wide transition-all ${
              isDarkMode 
                ? 'border-gray-600 bg-gray-800 text-gray-300 hover:bg-gray-700' 
                : 'border-gray-200 bg-white text-[#111827] hover:bg-gray-50'
            }`}
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={isSubmitting}
            className="h-9 px-4 rounded bg-[#0F52BA] text-white text-sm font-medium uppercase tracking-wide hover:bg-[#0A3d8F] focus:outline-none focus:ring-2 focus:ring-[#0F52BA] focus:ring-offset-1 transition-all flex items-center gap-2 disabled:opacity-50"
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
                Save User
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
