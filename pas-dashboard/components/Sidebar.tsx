'use client';

import React from 'react';
import { TabType } from '@/types';

interface SidebarProps {
  activeTab: TabType;
  onTabChange: (tab: TabType) => void;
  onLogout: () => void;
  isDarkMode: boolean;
  onToggleTheme: () => void;
}

const menuItems: { id: TabType; label: string; icon: string }[] = [
  { id: 'announcements', label: 'Announcements', icon: 'campaign' },
  { id: 'users', label: 'Users', icon: 'people' },
  { id: 'zones', label: 'Zones', icon: 'location_on' },
  { id: 'tts', label: 'TTS Studio', icon: 'mic' },
  { id: 'health', label: 'System Health', icon: 'monitoring' },
  { id: 'settings', label: 'Settings', icon: 'settings' },
];

export default function Sidebar({ activeTab, onTabChange, onLogout, isDarkMode, onToggleTheme }: SidebarProps) {
  return (
    <aside className="w-64 shrink-0 h-full bg-[#101722] text-white flex flex-col overflow-y-auto">
      {/* Logo — inline with the title; fixed 81px height to line up with the main Header,
          logo pushed to the left edge, title never truncated. */}
      <div className="h-[85px] flex items-center border-b border-gray-800 pl-4 pr-3">
        <div className="flex items-center gap-4 min-w-0">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/pas-logo.svg" alt="PAS Engine" className="h-9 w-9 shrink-0" />
          {/* Full product name stacked (Telephone Interface Module), vertically
              centered against the logo by the parent's items-center. */}
          <h1
            className="text-[13px] font-bold text-white tracking-wide whitespace-nowrap leading-[1.25]"
            style={{ fontFamily: 'Space Grotesk, sans-serif' }}
          >
            <span className="block">Telephone</span>
            <span className="block">Interface</span>
            <span className="block">Module</span>
          </h1>
        </div>
      </div>
      
      {/* Navigation */}
      <nav className="flex-1 p-4">
        <ul className="space-y-1">
          {menuItems.map((item) => (
            <li key={item.id}>
              <button
                onClick={() => onTabChange(item.id)}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-lg transition-all text-left ${
                  activeTab === item.id
                    ? 'bg-[#0F52BA] text-white'
                    : 'text-gray-400 hover:bg-gray-800 hover:text-white'
                }`}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                <span className="material-symbols-outlined text-[20px]">{item.icon}</span>
                <span className="font-medium text-sm">{item.label}</span>
                {activeTab === item.id && (
                  <span className="ml-auto w-1.5 h-1.5 bg-white rounded-full" />
                )}
              </button>
            </li>
          ))}
        </ul>
      </nav>
      
      {/* Bottom Section: Theme Toggle + Logout */}
      <div className="p-4 border-t border-gray-800 space-y-3">
        {/* Dark Mode Toggle */}
        <button
          onClick={onToggleTheme}
          className="w-full flex items-center gap-3 px-4 py-2 rounded-lg text-gray-400 hover:bg-gray-800 hover:text-white transition-all text-left"
          style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
        >
          <span className="material-symbols-outlined text-[20px]">
            {isDarkMode ? 'light_mode' : 'dark_mode'}
          </span>
          <span className="font-medium text-sm">
            {isDarkMode ? 'Light Mode' : 'Dark Mode'}
          </span>
        </button>

        {/* Logout Button */}
        <button
          onClick={onLogout}
          className="w-full flex items-center gap-3 px-4 py-2 rounded-lg text-red-400 hover:bg-red-900/30 hover:text-red-300 transition-all text-left"
          style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
        >
          <span className="material-symbols-outlined text-[20px]">logout</span>
          <span className="font-medium text-sm">Sign Out</span>
        </button>

        {/* System Status */}
        <div className="flex items-center gap-3 px-4 py-2">
          <div className="w-8 h-8 bg-[#0F52BA]/20 rounded-full flex items-center justify-center">
            <span className="material-symbols-outlined text-[16px] text-[#0F52BA]">shield</span>
          </div>
          <div className="flex-1 min-w-0">
            <p 
              className="text-sm font-medium text-white truncate"
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              System Secure
            </p>
            <p 
              className="text-[11px] text-emerald-400 font-mono"
              style={{ fontFamily: 'JetBrains Mono, monospace' }}
            >
              ● PROTECTED
            </p>
          </div>
        </div>
      </div>
    </aside>
  );
}
