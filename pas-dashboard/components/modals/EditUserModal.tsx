'use client';

import React, { useState, useEffect } from 'react';
import { Passkey } from '@/types';

interface EditUserModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (id: number, updates: { name?: string; passkey?: string }) => Promise<boolean>;
  user: Passkey | null;
  isDarkMode?: boolean;
}

export default function EditUserModal({ isOpen, onClose, onSubmit, user, isDarkMode = false }: EditUserModalProps) {
  const [name, setName] = useState('');
  const [passkey, setPasskey] = useState('');
  const [showPin, setShowPin] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');

  // Reset form when user changes
  useEffect(() => {
    if (user) {
      setName(user.name || '');
      setPasskey(user.passkey || '');
    } else {
      setName('');
      setPasskey('');
    }
    setError('');
    setShowPin(false);
  }, [user, isOpen]);

  if (!isOpen || !user) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');

    if (!name.trim()) {
      setError('Name is required');
      return;
    }

    const updates: { name?: string; passkey?: string } = {};
    
    // Only include changed fields
    if (name.trim() !== user.name) {
      updates.name = name.trim();
    }
    if (passkey.trim() && passkey.trim() !== user.passkey) {
      // Validate PIN is 4 digits
      if (!/^\d{4}$/.test(passkey.trim())) {
        setError('PIN must be exactly 4 digits');
        return;
      }
      updates.passkey = passkey.trim();
    }

    // If nothing changed, just close
    if (Object.keys(updates).length === 0) {
      onClose();
      return;
    }

    setIsSubmitting(true);
    try {
      const success = await onSubmit(user.id, updates);
      if (success) {
        onClose();
      } else {
        setError('Failed to update user');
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
      <div className={`relative w-full max-w-md rounded-lg shadow-xl ${
        isDarkMode ? 'bg-gray-800 border border-gray-700' : 'bg-white'
      }`}>
        {/* Header */}
        <div className={`flex items-center justify-between px-6 py-4 border-b ${
          isDarkMode ? 'border-gray-700' : 'border-gray-200'
        }`}>
          <div>
            <h3 className={`text-lg font-semibold ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>
              Edit User
            </h3>
            <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
              Update user details and access PIN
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

          {/* User ID Display */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              User ID
            </label>
            <input
              type="text"
              value={`#${user.id}`}
              disabled
              className={`block w-full px-3 py-2 border rounded text-sm bg-gray-100 ${
                isDarkMode 
                  ? 'border-gray-600 text-gray-500' 
                  : 'border-gray-300 text-gray-500'
              }`}
            />
          </div>

          {/* Name Input */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              Full Name <span className="text-red-500">*</span>
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Enter full name"
              className={`block w-full px-3 py-2 border rounded text-sm focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                isDarkMode 
                  ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500' 
                  : 'bg-white border-gray-300 text-[#111827]'
              }`}
              required
            />
          </div>

          {/* PIN Input */}
          <div>
            <label className={`block text-sm font-medium mb-1 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
              Access PIN
            </label>
            <div className="relative">
              <input
                type={showPin ? 'text' : 'password'}
                value={passkey}
                onChange={(e) => setPasskey(e.target.value)}
                placeholder="Enter new 4-digit PIN (optional)"
                maxLength={4}
                className={`block w-full px-3 py-2 pr-10 border rounded text-sm font-mono focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] ${
                  isDarkMode 
                    ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500' 
                    : 'bg-white border-gray-300 text-[#111827]'
                }`}
              />
              <button
                type="button"
                onClick={() => setShowPin(!showPin)}
                className={`absolute inset-y-0 right-0 px-3 flex items-center ${
                  isDarkMode ? 'text-gray-400 hover:text-white' : 'text-gray-500 hover:text-gray-700'
                }`}
              >
                <span className="material-symbols-outlined text-[20px]">
                  {showPin ? 'visibility_off' : 'visibility'}
                </span>
              </button>
            </div>
            <p className={`mt-1 text-xs ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>
              Leave empty to keep current PIN. PIN must be 4 digits.
            </p>
            {/* Current PIN Display */}
            {user.passkey && (
              <div className={`mt-2 p-2 rounded text-sm ${
                isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-50 text-gray-600'
              }`}>
                <span className="text-xs uppercase tracking-wide">Current PIN: </span>
                <span className="font-mono font-medium">{user.passkey}</span>
              </div>
            )}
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
