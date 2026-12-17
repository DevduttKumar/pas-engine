'use client';

import React, { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Log, Passkey, Zone, TabType } from '@/types';
import {
  fetchLogs,
  fetchPasskeys,
  fetchZones,
  createPasskey,
  createZone,
  fetchSetupStatus,
  LogsResponse,
  PaginationInfo,
} from '@/lib/api';

// Components
import Sidebar from '@/components/Sidebar';
import Header from '@/components/Header';
import AnnouncementsPanel from '@/components/panels/AnnouncementsPanel';
import UsersPanel from '@/components/panels/UsersPanel';
import ZonesPanel from '@/components/panels/ZonesPanel';
import TTSManagementPanel from '@/components/panels/TTSManagementPanel';
import SystemHealthPanel from '@/components/panels/SystemHealthPanel';
import SettingsPanel from '@/components/panels/SettingsPanel';
import SetupWizard from '@/components/SetupWizard';
import MessageToast from '@/components/MessageToast';

// Auth hook
function useAuth() {
  const router = useRouter();
  const [user, setUser] = useState<{ username: string; role: string; client_id: number } | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem('pas_token');
    const userData = localStorage.getItem('pas_user');
    
    if (!token) {
      router.push('/login');
      return;
    }

    if (userData) {
      setUser(JSON.parse(userData));
    }
    setIsLoading(false);
  }, [router]);

  const logout = () => {
    localStorage.removeItem('pas_token');
    localStorage.removeItem('pas_user');
    router.push('/login');
  };

  return { user, isLoading, logout };
}

// Theme hook
function useTheme() {
  const [isDarkMode, setIsDarkMode] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem('pas_theme');
    if (saved) {
      setIsDarkMode(saved === 'dark');
    } else {
      setIsDarkMode(window.matchMedia('(prefers-color-scheme: dark)').matches);
    }
  }, []);

  const toggleTheme = () => {
    const newMode = !isDarkMode;
    setIsDarkMode(newMode);
    localStorage.setItem('pas_theme', newMode ? 'dark' : 'light');
  };

  return { isDarkMode, toggleTheme };
}

export default function Dashboard() {
  const router = useRouter();
  const { user, isLoading: authLoading, logout } = useAuth();
  const { isDarkMode, toggleTheme } = useTheme();
  
  // Active tab state
  const [activeTab, setActiveTab] = useState<TabType>('announcements');
  
  // Data states
  const [announcements, setAnnouncements] = useState<Log[]>([]);
  const [users, setUsers] = useState<Passkey[]>([]);
  const [zones, setZones] = useState<Zone[]>([]);
  
  // Pagination state for announcements
  const [announcementsPagination, setAnnouncementsPagination] = useState<PaginationInfo>({
    page: 1,
    limit: 20,
    total_count: 0,
    total_pages: 0,
    has_next: false,
    has_prev: false
  });
  
  // Loading states
  const [isLoading, setIsLoading] = useState(false);

  // First-login site wizard (blocks main UI until complete)
  const [setupComplete, setSetupComplete] = useState<boolean | null>(null);
  const [setupCheckDone, setSetupCheckDone] = useState(false);
  
  // Message/Notification state
  const [message, setMessage] = useState<{ text: string; type: 'success' | 'error' | 'info' } | null>(null);

  // Show message helper
  const showMessage = (text: string, type: 'success' | 'error' | 'info' = 'info') => {
    setMessage({ text, type });
    setTimeout(() => setMessage(null), 4000);
  };

  // Check whether the site onboarding wizard is still required
  useEffect(() => {
    if (authLoading || !user) return;
    let cancelled = false;
    (async () => {
      try {
        const s = await fetchSetupStatus();
        if (!cancelled) {
          // null = auth/API issue; treat as complete so we don't soft-lock
          setSetupComplete(s ? s.setup_complete : true);
        }
      } catch {
        if (!cancelled) setSetupComplete(true);
      } finally {
        if (!cancelled) setSetupCheckDone(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [user, authLoading]);

  // Load data based on active tab (only after setup is done)
  useEffect(() => {
    if (authLoading || !user || setupComplete !== true) return;
    
    const loadData = async () => {
      setIsLoading(true);
      try {
        switch (activeTab) {
          case 'announcements':
            const logsData = await fetchLogs(announcementsPagination.page, 20);
            setAnnouncements(logsData.logs);
            setAnnouncementsPagination(logsData.pagination);
            break;
          case 'users':
            const usersData = await fetchPasskeys();
            setUsers(usersData);
            break;
          case 'zones':
            const zonesData = await fetchZones();
            setZones(zonesData);
            break;
        }
      } catch (err) {
        showMessage('Failed to load data', 'error');
      } finally {
        setIsLoading(false);
      }
    };

    loadData();
  }, [activeTab, user, authLoading, announcementsPagination.page, setupComplete]);
  
  // Handle page change for announcements
  const handleAnnouncementsPageChange = (newPage: number) => {
    setAnnouncementsPagination(prev => ({ ...prev, page: newPage }));
  };

  // Re-fetch the current page of announcements (refresh button)
  const refreshAnnouncements = async () => {
    setIsLoading(true);
    try {
      const logsData = await fetchLogs(announcementsPagination.page, 20);
      setAnnouncements(logsData.logs);
      setAnnouncementsPagination(logsData.pagination);
    } catch (err) {
      showMessage('Failed to refresh announcements', 'error');
    } finally {
      setIsLoading(false);
    }
  };

  // Handle add user
  const handleAddUser = async (name: string, passkey: string) => {
    showMessage('Saving...', 'info');
    try {
      const result = await createPasskey(name, passkey);
      if (result.status === 'success') {
        showMessage('User added successfully!', 'success');
        const updated = await fetchPasskeys();
        setUsers(updated);
        return true;
      } else {
        showMessage(result.message || 'Failed to add user', 'error');
        return false;
      }
    } catch (err) {
      showMessage('Error adding user', 'error');
      return false;
    }
  };

  // Handle add zone
  const handleAddZone = async (values: import('@/types').ZoneFormValues) => {
    showMessage('Saving...', 'info');
    try {
      const result = await createZone(values);
      if (result.status === 'success') {
        showMessage('Zone added successfully!', 'success');
        const updated = await fetchZones();
        setZones(updated);
        return true;
      } else {
        showMessage(result.message || 'Failed to add zone', 'error');
        return false;
      }
    } catch (err) {
      showMessage('Error adding zone', 'error');
      return false;
    }
  };

  // Refresh functions
  const refreshUsers = async () => {
    try {
      const updated = await fetchPasskeys();
      setUsers(updated);
    } catch (err) {
      console.error('Failed to refresh users');
    }
  };

  const refreshZones = async () => {
    try {
      const updated = await fetchZones();
      setZones(updated);
    } catch (err) {
      console.error('Failed to refresh zones');
    }
  };

  // Render active panel
  const renderPanel = () => {
    switch (activeTab) {
      case 'announcements':
        return (
          <AnnouncementsPanel
            announcements={announcements}
            isLoading={isLoading}
            isDarkMode={isDarkMode}
            pagination={announcementsPagination}
            onPageChange={handleAnnouncementsPageChange}
            onRefresh={refreshAnnouncements}
          />
        );
      case 'users':
        return (
          <UsersPanel
            users={users}
            isLoading={isLoading}
            isDarkMode={isDarkMode}
            onAddUser={handleAddUser}
            onRefresh={refreshUsers}
          />
        );
      case 'zones':
        return (
          <ZonesPanel
            zones={zones}
            isLoading={isLoading}
            isDarkMode={isDarkMode}
            onAddZone={handleAddZone}
            onRefresh={refreshZones}
          />
        );
      case 'tts':
        return <TTSManagementPanel isDarkMode={isDarkMode} />;
      case 'health':
        return <SystemHealthPanel isDarkMode={isDarkMode} />;
      case 'settings':
        return (
          <SettingsPanel 
            user={user} 
            isDarkMode={isDarkMode}
            onLogout={logout}
          />
        );
      default:
        return null;
    }
  };

  if (authLoading || !setupCheckDone) {
    return (
      <div className={`min-h-screen flex items-center justify-center ${isDarkMode ? 'bg-gray-900' : 'bg-gray-50'}`}>
        <div className="flex flex-col items-center gap-4">
          <div className="w-8 h-8 border-4 border-[#0F52BA] border-t-transparent rounded-full animate-spin" />
          <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Loading...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  if (setupComplete === false) {
    return (
      <SetupWizard
        user={user}
        isDarkMode={isDarkMode}
        onLogout={logout}
        onComplete={() => setSetupComplete(true)}
      />
    );
  }

  return (
    <div className={`h-screen flex overflow-hidden ${isDarkMode ? 'bg-gray-900' : 'bg-[#F8F9FA]'}`}>
      {/* Sidebar — fixed full viewport height; never scrolls with the page */}
      <Sidebar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        onLogout={logout}
        isDarkMode={isDarkMode}
        onToggleTheme={toggleTheme}
      />

      {/* Main Content — the only scroll container */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        <Header user={user} isDarkMode={isDarkMode} />

        <main className="flex-1 overflow-auto p-6">
          {renderPanel()}
        </main>
      </div>
      
      {/* Message Toast */}
      {message && <MessageToast message={message.text} type={message.type} isDarkMode={isDarkMode} />}
    </div>
  );
}
