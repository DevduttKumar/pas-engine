'use client';

import React, { useState, useMemo, useRef, useEffect } from 'react';
import { Log } from '@/types';
import { PaginationInfo, API_BASE } from '@/lib/api';

interface AnnouncementsPanelProps {
  announcements: Log[];
  isLoading: boolean;
  isDarkMode?: boolean;
  pagination?: PaginationInfo;
  onPageChange?: (page: number) => void;
  onRefresh?: () => void | Promise<void>;
}

type FilterType = 'all' | 'completed' | 'failed' | 'abandoned';
type ExpandedRow = number | null;

// Global audio element to persist across renders
let globalAudio: HTMLAudioElement | null = null;

const stopGlobalAudio = () => {
  if (globalAudio) {
    globalAudio.pause();
    globalAudio.src = '';
    globalAudio.load();
    globalAudio = null;
  }
};

const statusConfig: Record<string, { bg: string; text: string; dot: string; darkBg: string; darkText: string }> = {
  completed: { 
    bg: 'bg-green-100', text: 'text-green-700', dot: 'bg-green-500',
    darkBg: 'bg-green-900/30', darkText: 'text-green-400'
  },
  authenticated: { 
    bg: 'bg-green-100', text: 'text-green-700', dot: 'bg-green-500',
    darkBg: 'bg-green-900/30', darkText: 'text-green-400'
  },
  failed: {
    bg: 'bg-red-100', text: 'text-red-700', dot: 'bg-red-500',
    darkBg: 'bg-red-900/30', darkText: 'text-red-400'
  },
  // The backend persists a failed call as status='error'. Alias it so the badge
  // renders red (not the green 'completed' fallback) and reads as "Failed".
  error: {
    bg: 'bg-red-100', text: 'text-red-700', dot: 'bg-red-500',
    darkBg: 'bg-red-900/30', darkText: 'text-red-400'
  },
  // Caller entered the IVR but hung up before completing (no PIN/zone finished).
  abandoned: {
    bg: 'bg-amber-100', text: 'text-amber-700', dot: 'bg-amber-500',
    darkBg: 'bg-amber-900/30', darkText: 'text-amber-400'
  },
  active: { 
    bg: 'bg-blue-100', text: 'text-blue-700', dot: 'bg-blue-500',
    darkBg: 'bg-blue-900/30', darkText: 'text-blue-400'
  },
  IN_PROGRESS: { 
    bg: 'bg-blue-100', text: 'text-blue-700', dot: 'bg-blue-500',
    darkBg: 'bg-blue-900/30', darkText: 'text-blue-400'
  },
  SUCCESS: {
    bg: 'bg-green-100', text: 'text-green-700', dot: 'bg-green-500',
    darkBg: 'bg-green-900/30', darkText: 'text-green-400'
  },
};

// Human-readable reason a call failed, from the backend's fail_reason code.
const failReasonText = (reason: string): string => {
  switch (reason) {
    case 'pin': return 'wrong PIN ×3';
    case 'zone': return 'invalid zone ×3';
    case 'no_amp': return 'no amplifier for zone';
    default: return reason;
  }
};

// Generate initials from name
function getInitials(name: string): string {
  if (!name || name === 'Unknown') return 'UN';
  return name
    .split(' ')
    .map(n => n[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

// Format UTC date to IST (GMT+5:30) - simple function, no hooks
function formatToIST(isoString: string): string {
  if (!isoString) return '--';
  
  try {
    // Ensure the string is treated as UTC by appending Z if not present
    const utcString = isoString.endsWith('Z') ? isoString : isoString + 'Z';
    
    // Parse as UTC
    const utcDate = new Date(utcString);
    
    // Add 5 hours 30 minutes for IST (GMT+5:30)
    const istOffsetMs = (5 * 60 + 30) * 60 * 1000; // 19,800,000 ms
    const istTimestamp = utcDate.getTime() + istOffsetMs;
    const istDate = new Date(istTimestamp);
    
    // Format as DD MMM YYYY, HH:MM using UTC methods (since we've already added offset)
    const day = istDate.getUTCDate().toString().padStart(2, '0');
    const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const month = monthNames[istDate.getUTCMonth()];
    const year = istDate.getUTCFullYear();
    const hours = istDate.getUTCHours().toString().padStart(2, '0');
    const minutes = istDate.getUTCMinutes().toString().padStart(2, '0');
    
    return `${day} ${month} ${year}, ${hours}:${minutes}`;
  } catch (e) {
    console.error('[IST] Error:', e);
    return isoString; // Fallback to raw string if parsing fails
  }
}

// Format duration from seconds
function formatDuration(seconds: number | null | undefined): string {
  if (!seconds || seconds <= 0) return '--:--';
  const minutes = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${minutes.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
}

export default function AnnouncementsPanel({ 
  announcements, 
  isLoading, 
  isDarkMode = false,
  pagination,
  onPageChange,
  onRefresh
}: AnnouncementsPanelProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [isRefreshing, setIsRefreshing] = useState(false);

  const handleRefresh = async () => {
    if (!onRefresh || isRefreshing) return;
    setIsRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setIsRefreshing(false);
    }
  };
  const [filter, setFilter] = useState<FilterType>('all');
  const [expandedRow, setExpandedRow] = useState<ExpandedRow>(null);
  const [playingAudio, setPlayingAudio] = useState<number | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioError, setAudioError] = useState<string | null>(null);
  const [isLoadingAudio, setIsLoadingAudio] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [audioTime, setAudioTime] = useState({ current: 0, duration: 0 });
  const audioContainerRef = useRef<HTMLDivElement | null>(null);

  // Cleanup audio on unmount
  useEffect(() => {
    return () => {
      stopGlobalAudio();
    };
  }, []);

  // Stop audio when playingAudio changes to null
  useEffect(() => {
    if (!playingAudio) {
      stopGlobalAudio();
      setIsPaused(false);
    }
  }, [playingAudio]);

  // Stop audio when clicking outside the audio player
  const handleContainerClick = (e: React.MouseEvent) => {
    // Only process if audio is currently playing
    if (!playingAudio) return;
    
    const clickedElement = e.target as HTMLElement;
    
    // Check if click is on the audio element itself or its controls (including volume/mute)
    const isClickOnAudio = clickedElement.tagName === 'AUDIO' || 
                           clickedElement.closest('audio') !== null;
    
    // Check if click is inside audio container
    const isClickInsideContainer = audioContainerRef.current?.contains(clickedElement) ?? false;
    
    // Check if click is on play button (which is outside container when playing)
    const isClickOnPlayButton = clickedElement.closest('button') !== null;
    
    // If click is outside audio and container, stop the audio
    if (!isClickOnAudio && !isClickInsideContainer && !isClickOnPlayButton) {
      // Prevent default and stop propagation to ensure we handle this
      e.preventDefault();
      e.stopPropagation();
      
      // Stop the audio and update state
      setPlayingAudio(null);
      setAudioUrl(null);
      setAudioError(null);
      // audioRef cleanup will be handled by the useEffect above
    }
  };

  // Filter announcements
  const filteredAnnouncements = useMemo(() => {
    let result = [...announcements];
    
    // Apply status filter. The backend only ever persists two outcomes:
    //   'completed'  → a broadcast that finished
    //   'error'      → a broadcast that failed
    // (auth failures such as a wrong PIN are never written to the log at all.)
    // Match case-insensitively and treat the known synonyms as one bucket.
    const norm = (s: string) => (s || '').toLowerCase();
    if (filter === 'completed') {
      result = result.filter(a => ['completed', 'success'].includes(norm(a.status)));
    } else if (filter === 'failed') {
      result = result.filter(a => ['failed', 'error'].includes(norm(a.status)));
    } else if (filter === 'abandoned') {
      result = result.filter(a => norm(a.status) === 'abandoned');
    }
    
    // Apply search
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      result = result.filter(a =>
        (a.officer_name && a.officer_name.toLowerCase().includes(query)) ||
        (a.zone_name && a.zone_name.toLowerCase().includes(query)) ||
        (a.caller_number && a.caller_number.toLowerCase().includes(query)) ||
        a.call_uuid.toLowerCase().includes(query)
      );
    }
    
    return result;
  }, [announcements, searchQuery, filter]);

  const toggleExpand = (id: number) => {
    // Stop any playing audio when switching rows
    if (expandedRow !== id && playingAudio) {
      stopGlobalAudio();
      setPlayingAudio(null);
      setAudioUrl(null);
    }
    setExpandedRow(expandedRow === id ? null : id);
    setAudioError(null);
  };

  const handlePlay = async (e: React.MouseEvent, announcement: Log) => {
    e.stopPropagation();
    
    // If already playing this announcement, stop it
    if (playingAudio === announcement.id) {
      stopGlobalAudio();
      setPlayingAudio(null);
      return;
    }
    
    setIsLoadingAudio(true);
    setAudioError(null);
    
    try {
      // Stop any existing audio first
      stopGlobalAudio();
      
      // Create new global audio element
      const url = `${API_BASE}/api/logs/${announcement.id}/recording?t=${Date.now()}`;
      const audio = new Audio(url);
      globalAudio = audio;
      
      setAudioUrl(url);
      setPlayingAudio(announcement.id);
      setIsPaused(false);
      setAudioTime({ current: 0, duration: 0 });
      
      audio.onended = () => {
        setPlayingAudio(null);
        setIsPaused(false);
        setAudioTime({ current: 0, duration: 0 });
        globalAudio = null;
      };
      
      audio.onerror = () => {
        console.error('Audio element error');
        setAudioError('Failed to play recording');
        setPlayingAudio(null);
        setIsPaused(false);
        globalAudio = null;
      };
      
      audio.ontimeupdate = () => {
        setAudioTime({
          current: Math.floor(audio.currentTime),
          duration: Math.floor(audio.duration || 0)
        });
      };
      
      audio.onloadedmetadata = () => {
        setAudioTime(prev => ({
          ...prev,
          duration: Math.floor(audio.duration || 0)
        }));
      };
      
      await audio.play();
    } catch (error) {
      console.error('Audio playback error:', error);
      setAudioError('No recording available for this call');
      globalAudio = null;
    } finally {
      setIsLoadingAudio(false);
    }
  };

  const handleDownload = async (e: React.MouseEvent, announcement: Log) => {
    e.stopPropagation();
    
    try {
      const url = `${API_BASE}/api/logs/${announcement.id}/recording`;
      const response = await fetch(url);
      
      if (!response.ok) {
        alert('Recording not found');
        return;
      }
      
      const blob = await response.blob();
      const downloadUrl = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = downloadUrl;
      a.download = `recording_${announcement.call_uuid}.wav`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(downloadUrl);
    } catch (error) {
      console.error('Download error:', error);
      alert('Failed to download recording');
    }
  };

  const getStatusBadge = (status: string) => {
    const key = (status || '').toLowerCase();
    const config = statusConfig[status] || statusConfig[key] || statusConfig.completed;
    const isActive = status === 'IN_PROGRESS' || status === 'active';
    // Present the DB status in the user's vocabulary: 'error' → "Failed".
    const labelMap: Record<string, string> = {
      IN_PROGRESS: 'Active',
      error: 'Failed',
      abandoned: 'Abandoned',
      success: 'Completed',
      SUCCESS: 'Completed',
    };
    const label = labelMap[status] || status.charAt(0).toUpperCase() + status.slice(1);

    return (
      <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
        isDarkMode ? `${config.darkBg} ${config.darkText}` : `${config.bg} ${config.text}`
      }`}>
        <span className={`w-1.5 h-1.5 rounded-full ${config.dot} ${isActive ? 'animate-pulse' : ''}`} />
        {label}
      </span>
    );
  };

  if (isLoading) {
    return (
      <div className={`flex items-center justify-center h-64 ${isDarkMode ? 'text-gray-400' : 'text-gray-600'}`}>
        <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-[#0F52BA]" />
      </div>
    );
  }

  return (
    <div className="space-y-6" onClick={handleContainerClick}>
      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
        <div>
          <h2 
            className={`text-3xl font-black tracking-tight ${isDarkMode ? 'text-white' : 'text-slate-900'}`}
            style={{ fontFamily: 'Space Grotesk, sans-serif' }}
          >
            Announcements History
          </h2>
          <p className={`mt-1 ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
            Manage and review all past broadcasting activities
          </p>
        </div>
        
        {/* Filter Tabs */}
        <div className={`flex p-1 rounded-xl ${isDarkMode ? 'bg-gray-800' : 'bg-slate-200'}`}>
          {([
            { id: 'all', label: 'All' },
            { id: 'completed', label: 'Completed' },
            { id: 'failed', label: 'Failed' },
            { id: 'abandoned', label: 'Abandoned' }
          ] as const).map((f) => (
            <button
              key={f.id}
              onClick={() => setFilter(f.id)}
              className={`px-4 py-1.5 text-sm font-bold rounded-lg transition-all ${
                filter === f.id
                  ? isDarkMode 
                    ? 'bg-gray-700 shadow-sm text-[#0F52BA]' 
                    : 'bg-white shadow-sm text-[#0F52BA]'
                  : isDarkMode 
                    ? 'text-gray-400 hover:text-white' 
                    : 'text-slate-600 hover:text-[#0F52BA]'
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      {/* Search Bar (Header Style) */}
      <div className="flex items-center gap-4">
        <div className="relative flex-1 max-w-md">
          <span className={`material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-lg ${
            isDarkMode ? 'text-gray-500' : 'text-slate-400'
          }`}>search</span>
          <input
            type="text"
            placeholder="Search by dialer or zone..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className={`w-full pl-10 pr-4 py-2 border-none rounded-lg focus:ring-2 focus:ring-[#0F52BA] text-sm transition-all ${
              isDarkMode
                ? 'bg-gray-800 text-white placeholder-gray-500'
                : 'bg-slate-100 text-slate-900 placeholder-slate-500'
            }`}
          />
        </div>

        {onRefresh && (
          <button
            onClick={handleRefresh}
            disabled={isRefreshing}
            title="Refresh announcements"
            className={`ml-auto flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-semibold border transition-colors disabled:opacity-50 ${
              isDarkMode
                ? 'border-gray-700 text-gray-200 hover:bg-gray-800'
                : 'border-slate-200 text-slate-700 hover:bg-slate-50'
            }`}
          >
            <span className={`material-symbols-outlined text-lg ${isRefreshing ? 'animate-spin' : ''}`}>refresh</span>
            Refresh
          </button>
        )}
      </div>

      {/* Table Card */}
      <div className={`rounded-xl overflow-hidden border ${
        isDarkMode ? 'bg-gray-800/30 border-gray-700' : 'bg-white border-slate-200'
      }`}>
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className={`uppercase text-[10px] font-bold tracking-wider ${
              isDarkMode ? 'bg-gray-800/50 text-gray-400' : 'bg-slate-50 text-slate-500'
            }`}>
              <th className="px-6 py-4">Time</th>
              <th className="px-6 py-4">Dialer</th>
              <th className="px-6 py-4">Target Zone</th>
              <th className="px-6 py-4">Status</th>
              <th className="px-6 py-4">Duration</th>
              <th className="px-6 py-4 w-10"></th>
            </tr>
          </thead>
          <tbody className={`divide-y ${isDarkMode ? 'divide-gray-700' : 'divide-slate-100'}`}>
            {filteredAnnouncements.length === 0 ? (
              <tr>
                <td colSpan={6} className={`px-6 py-12 text-center ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
                  <span className="material-symbols-outlined text-4xl mb-2 block">campaign</span>
                  <p>No announcements found</p>
                </td>
              </tr>
            ) : (
              filteredAnnouncements.map((announcement) => (
                <React.Fragment key={announcement.id}>
                  <tr 
                    className={`transition-colors cursor-pointer ${
                      isDarkMode ? 'hover:bg-gray-700/30' : 'hover:bg-slate-50'
                    }`}
                    onClick={() => toggleExpand(announcement.id)}
                  >
                    <td className={`px-6 py-4 text-sm ${isDarkMode ? 'text-gray-300' : 'text-slate-900'}`}>
                      {formatToIST(announcement.created_at)}
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        {announcement.officer_name ? (
                          <>
                            <div className={`w-8 h-8 rounded-full flex items-center justify-center font-bold text-xs uppercase ${
                              isDarkMode ? 'bg-blue-900/30 text-blue-400' : 'bg-blue-100 text-blue-600'
                            }`}>
                              {getInitials(announcement.officer_name)}
                            </div>
                            <span className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
                              {announcement.officer_name}
                            </span>
                          </>
                        ) : (
                          // No passkey (failed auth / abandoned before login): show the caller's number.
                          <>
                            <div className={`w-8 h-8 rounded-full flex items-center justify-center ${
                              isDarkMode ? 'bg-gray-700 text-gray-400' : 'bg-slate-100 text-slate-500'
                            }`}>
                              <span className="material-symbols-outlined text-[16px]">call</span>
                            </div>
                            <span className={`text-sm ${isDarkMode ? 'text-gray-300' : 'text-slate-700'}`}>
                              {announcement.caller_number
                                ? <>Caller <span className="font-mono">{announcement.caller_number}</span></>
                                : 'Unknown caller'}
                            </span>
                          </>
                        )}
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      {announcement.zone_name ? (
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-tight ${
                          isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-slate-100 text-slate-600'
                        }`}>
                          {announcement.zone_name}
                        </span>
                      ) : (
                        <span className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>-</span>
                      )}
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex flex-col items-start gap-0.5">
                        {getStatusBadge(announcement.status)}
                        {announcement.fail_reason && (
                          <span className={`text-[11px] ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
                            {failReasonText(announcement.fail_reason)}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className={`px-6 py-4 text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-600'}`}>
                      {formatDuration(announcement.duration_seconds)}
                    </td>
                    <td className="px-6 py-4">
                      <button 
                        className={`transition-colors ${
                          expandedRow === announcement.id 
                            ? 'text-[#0F52BA]' 
                            : isDarkMode ? 'text-gray-400' : 'text-slate-400'
                        }`}
                      >
                        <span className="material-symbols-outlined">
                          {expandedRow === announcement.id ? 'expand_less' : 'expand_more'}
                        </span>
                      </button>
                    </td>
                  </tr>
                  
                  {/* Expanded Detail Row */}
                  {expandedRow === announcement.id && (
                    <tr className={isDarkMode ? 'bg-gray-900/30' : 'bg-slate-50'}>
                      <td className="px-6 py-6" colSpan={6}>
                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
                          {/* Audio Player */}
                          <div className="flex flex-col h-full">
                            <p className={`text-xs font-bold uppercase tracking-wider mb-3 ${isDarkMode ? 'text-gray-500' : 'text-slate-500'}`}>
                              Audio Recording
                            </p>
                            <div className={`flex-1 p-4 rounded-xl shadow-sm border flex items-center ${
                              isDarkMode 
                                ? 'bg-gray-800 border-gray-700' 
                                : 'bg-white border-slate-200'
                            }`}>
                              {audioError ? (
                                <div className={`w-full flex items-center gap-3 p-3 rounded-lg ${
                                  isDarkMode ? 'bg-red-900/20 text-red-400' : 'bg-red-50 text-red-600'
                                }`}>
                                  <span className="material-symbols-outlined">error</span>
                                  <span className="text-sm">{audioError}</span>
                                </div>
                              ) : (
                                <div ref={audioContainerRef} className="w-full flex items-center gap-4">
                                  {/* Show play button only when not playing */}
                                  {playingAudio !== announcement.id && (
                                    <button 
                                      onClick={(e) => handlePlay(e, announcement)}
                                      disabled={isLoadingAudio}
                                      className="flex-shrink-0 w-10 h-10 rounded-full bg-[#0F52BA] text-white flex items-center justify-center hover:bg-[#0A3d8F] transition-colors disabled:opacity-50"
                                    >
                                      <span className="material-symbols-outlined">
                                        {isLoadingAudio ? 'hourglass_empty' : 'play_arrow'}
                                      </span>
                                    </button>
                                  )}
                                  
                                  {playingAudio === announcement.id ? (
                                    // Show progress bar while global audio is playing
                                    <div className="flex-1 w-full flex items-center gap-2">
                                      <button
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          if (globalAudio) {
                                            if (globalAudio.paused) {
                                              globalAudio.play();
                                              setIsPaused(false);
                                            } else {
                                              globalAudio.pause();
                                              setIsPaused(true);
                                            }
                                          }
                                        }}
                                        className="flex-shrink-0 w-8 h-8 rounded-full bg-[#0F52BA] text-white flex items-center justify-center hover:bg-[#0A3d8F]"
                                      >
                                        <span className="material-symbols-outlined text-sm">
                                          {isPaused ? 'play_arrow' : 'pause'}
                                        </span>
                                      </button>
                                      <div className="flex-1 space-y-1">
                                        <div className={`h-2 w-full rounded-full overflow-hidden ${
                                          isDarkMode ? 'bg-gray-700' : 'bg-slate-200'
                                        }`}>
                                          <div className={`h-full bg-[#0F52BA] ${isPaused ? '' : 'animate-pulse'}`} style={{width: isPaused ? '50%' : '100%'}}></div>
                                        </div>
                                        <div className={`text-[10px] font-mono ${
                                          isDarkMode ? 'text-gray-400' : 'text-slate-500'
                                        }`}>
                                          {isPaused ? 'Paused' : 'Playing...'}
                                        </div>
                                      </div>
                                      
                                      {/* Playback timer */}
                                      <div className={`flex-shrink-0 text-xs font-mono ${
                                        isDarkMode ? 'text-gray-400' : 'text-slate-500'
                                      }`}>
                                        {formatDuration(audioTime.current)} / {formatDuration(audioTime.duration)}
                                      </div>
                                    </div>
                                  ) : (
                                    <div className="flex-1 w-full space-y-2">
                                      <div className={`h-1.5 w-full rounded-full overflow-hidden ${
                                        isDarkMode ? 'bg-gray-700' : 'bg-slate-100'
                                      }`}>
                                        <div className="h-full bg-[#0F52BA] w-0"></div>
                                      </div>
                                      <div className={`flex justify-between text-[10px] font-mono ${
                                        isDarkMode ? 'text-gray-500' : 'text-slate-500'
                                      }`}>
                                        <span>00:00</span>
                                        <span>--:--</span>
                                      </div>
                                    </div>
                                  )}
                                  
                                  {/* Download button - always visible on right extreme */}
                                  <button 
                                    onClick={(e) => handleDownload(e, announcement)}
                                    className={`flex-shrink-0 transition-colors p-2 rounded hover:bg-gray-100 dark:hover:bg-gray-700 ${
                                      isDarkMode ? 'text-gray-400 hover:text-white' : 'text-slate-400 hover:text-slate-600'
                                    }`}
                                    title="Download Recording"
                                  >
                                    <span className="material-symbols-outlined">download</span>
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                          
                          {/* Call Details - Match height with audio player */}
                          <div className="flex flex-col h-full">
                            <p className={`text-xs font-bold uppercase tracking-wider mb-3 ${isDarkMode ? 'text-gray-500' : 'text-slate-500'}`}>
                              Call Details
                            </p>
                            <div className={`flex-1 grid grid-cols-2 gap-3 text-xs ${isDarkMode ? 'text-gray-300' : 'text-slate-600'}`}>
                              {/* Call UUID */}
                              <div className={`p-3 rounded border flex flex-col ${
                                isDarkMode 
                                  ? 'bg-gray-800 border-gray-700' 
                                  : 'bg-white border-slate-100'
                              }`}>
                                <div className="flex items-center gap-2 mb-2">
                                  <span className={`material-symbols-outlined text-sm ${
                                    announcement.status === 'failed' ? 'text-red-500' : 'text-green-500'
                                  }`}>
                                    {announcement.status === 'failed' ? 'error' : 'check_circle'}
                                  </span>
                                  <span className="font-medium">Call UUID</span>
                                </div>
                                <div className={`font-mono text-[10px] break-all leading-relaxed flex-1 ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
                                  {announcement.call_uuid}
                                </div>
                              </div>
                              
                              {/* Timestamp */}
                              <div className={`p-3 rounded border flex flex-col ${
                                isDarkMode 
                                  ? 'bg-gray-800 border-gray-700' 
                                  : 'bg-white border-slate-100'
                              }`}>
                                <div className="flex items-center gap-2 mb-2">
                                  <span className="material-symbols-outlined text-sm text-[#0F52BA]">schedule</span>
                                  <span className="font-medium">Timestamp</span>
                                </div>
                                <div className={`flex-1 flex items-center ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
                                  {formatToIST(announcement.created_at)}
                                </div>
                              </div>
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {pagination && pagination.total_pages > 1 && (
        <div className="flex items-center justify-between">
          <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
            Showing {(pagination.page - 1) * pagination.limit + 1} to {Math.min(pagination.page * pagination.limit, pagination.total_count)} of {pagination.total_count} announcements
          </p>
          <div className="flex gap-2 items-center">
            {/* Previous button */}
            <button 
              onClick={() => onPageChange?.(pagination.page - 1)}
              disabled={!pagination.has_prev}
              className={`w-8 h-8 flex items-center justify-center rounded border transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                isDarkMode 
                  ? 'border-gray-700 text-gray-400 hover:bg-gray-800' 
                  : 'border-slate-200 text-slate-500 hover:bg-slate-50'
              }`}
            >
              <span className="material-symbols-outlined text-sm">chevron_left</span>
            </button>
            
            {/* Page numbers */}
            {Array.from({ length: Math.min(5, pagination.total_pages) }, (_, i) => {
              // Show pages around current page
              let pageNum;
              if (pagination.total_pages <= 5) {
                pageNum = i + 1;
              } else if (pagination.page <= 3) {
                pageNum = i + 1;
              } else if (pagination.page >= pagination.total_pages - 2) {
                pageNum = pagination.total_pages - 4 + i;
              } else {
                pageNum = pagination.page - 2 + i;
              }
              
              const isActive = pageNum === pagination.page;
              
              return (
                <button
                  key={pageNum}
                  onClick={() => onPageChange?.(pageNum)}
                  className={`w-8 h-8 flex items-center justify-center rounded text-sm font-bold transition-colors ${
                    isActive
                      ? 'bg-[#0F52BA] text-white'
                      : isDarkMode 
                        ? 'border border-gray-700 text-gray-400 hover:bg-gray-800' 
                        : 'border border-slate-200 text-slate-500 hover:bg-slate-50'
                  }`}
                >
                  {pageNum}
                </button>
              );
            })}
            
            {/* Next button */}
            <button 
              onClick={() => onPageChange?.(pagination.page + 1)}
              disabled={!pagination.has_next}
              className={`w-8 h-8 flex items-center justify-center rounded border transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${
                isDarkMode 
                  ? 'border-gray-700 text-gray-400 hover:bg-gray-800' 
                  : 'border-slate-200 text-slate-500 hover:bg-slate-50'
              }`}
            >
              <span className="material-symbols-outlined text-sm">chevron_right</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
