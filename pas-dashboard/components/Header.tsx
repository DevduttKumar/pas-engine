'use client';

import React from 'react';

interface HeaderProps {
  user: { username: string; role: string; client_id: number } | null;
  isDarkMode: boolean;
}

export default function Header({ user, isDarkMode }: HeaderProps) {
  return (
    <header className={`border-b px-6 py-4 ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
      <div className="flex items-center justify-between">
        <div>
          <h2 
            className={`text-lg font-semibold ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
            style={{ fontFamily: 'Space Grotesk, sans-serif' }}
          >
            Dashboard
          </h2>
          <p 
            className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-[#6B7280]'}`}
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            Manage your announcement system
          </p>
        </div>
        
        <div className="flex items-center gap-4">
          {/* User Info */}
          {user && (
            <div className={`flex items-center gap-3 px-4 py-2 rounded-lg ${isDarkMode ? 'bg-gray-700' : 'bg-gray-50'}`}>
              <div className="w-8 h-8 bg-[#0F52BA] rounded-full flex items-center justify-center text-white text-sm font-bold">
                {user.username.charAt(0).toUpperCase()}
              </div>
              <div className="hidden sm:block">
                <p 
                  className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                >
                  {user.username}
                </p>
                <p 
                  className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-[#6B7280]'}`}
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                >
                  {user.role}
                </p>
              </div>
            </div>
          )}
          
          {/* Status Indicator */}
          <div 
            className="flex items-center gap-2 px-3 py-1.5 bg-emerald-50 text-emerald-700 rounded-full text-sm"
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            <span className="w-2 h-2 bg-emerald-500 rounded-full animate-pulse" />
            Online
          </div>
        </div>
      </div>
    </header>
  );
}
