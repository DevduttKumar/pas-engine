'use client';

import React, { useState, useEffect, useRef } from 'react';
import { API_BASE, resolveAudioUrl, apiFetch } from '@/lib/api';

interface TTSManagementPanelProps {
  isDarkMode?: boolean;
}

interface ScriptItem {
  id: number;
  script_type: string;
  name: string;
  text: string;
  voice: string;
  isActive: boolean;
  updatedAt: string;
  audioUrl?: string;
  isGenerating?: boolean;
}

interface VoiceOption {
  value: string;
  label: string;
  language: string;
  gender: string;
}

// The prompts the dialplan (pas_ivr.xml) actually plays — editing + deploying
// any of these changes live calls. This is the complete live IVR prompt set.
const messageTypes = [
  { value: 'welcome', label: 'Welcome / PIN Entry' },
  { value: 'zone_selection', label: 'Zone Selection' },
  { value: 'action_menu', label: 'Action Menu (Record/Live)' },
  { value: 'recording_prompt', label: 'Recording Instruction' },
  { value: 'confirmation', label: 'Confirmation Menu' },
  { value: 'broadcast_start', label: 'Broadcast Start (Live)' },
  { value: 'goodbye', label: 'Goodbye / Thank You' },
  { value: 'invalid_pin', label: 'Invalid PIN' },
  { value: 'invalid_zone', label: 'Invalid Zone' },
  { value: 'invalid_choice', label: 'Invalid Choice' },
  { value: 'max_retries', label: 'Max Retries' },
];

// On-device Piper voices (the actual model behind each profile). No cloud/Azure.
const voiceOptions: VoiceOption[] = [
  { value: 'female_en', label: 'Amy (English Female)', language: 'en-US', gender: 'Female' },
  { value: 'male_en', label: 'Ryan (English Male)', language: 'en-US', gender: 'Male' },
  { value: 'female_hi', label: 'Priyamvada (Hindi Female)', language: 'hi-IN', gender: 'Female' },
  { value: 'male_hi', label: 'Pratham (Hindi Male)', language: 'hi-IN', gender: 'Male' },
];


export default function TTSManagementPanel({ isDarkMode = false }: TTSManagementPanelProps) {
  const [scripts, setScripts] = useState<ScriptItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [selectedScript, setSelectedScript] = useState<ScriptItem | null>(null);
  const [isEditing, setIsEditing] = useState(false);
  const [isCreating, setIsCreating] = useState(false);
  const [editForm, setEditForm] = useState({ name: '', text: '', type: 'welcome', voice: 'female_en' });
  const [previewAudio, setPreviewAudio] = useState<string | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isDeploying, setIsDeploying] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error' | 'info'; text: string } | null>(null);
  const [activeTab, setActiveTab] = useState<'scripts' | 'voices' | 'batch'>('scripts');
  const [selectedVoice, setSelectedVoice] = useState('female_en');
  const [testText, setTestText] = useState('');
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playingScriptId, setPlayingScriptId] = useState<number | null>(null);
  const scriptAudioRef = useRef<HTMLAudioElement | null>(null);

  // Fetch scripts from backend on mount
  useEffect(() => {
    fetchScripts();
  }, []);

  // Fetch scripts from API
  const fetchScripts = async () => {
    setIsLoading(true);
    try {
      const response = await apiFetch(`${API_BASE}/api/ivr/scripts`);
      const data = await response.json();
      
      if (data.status === 'success') {
        // Map backend data to ScriptItem format
        const mappedScripts = data.data.map((script: any, index: number) => ({
          id: index + 1,
          script_type: script.script_type,
          name: script.name,
          text: script.text,
          voice: script.voice || 'female_en',
          isActive: script.is_active,
          updatedAt: script.updated_at ? new Date(script.updated_at).toLocaleDateString() : 'Unknown',
          audioUrl: script.audio_url,
        }));
        setScripts(mappedScripts);
      } else {
        showMessage('Failed to load scripts', 'error');
      }
    } catch (error) {
      console.error('Error fetching scripts:', error);
      showMessage('Error loading scripts from server', 'error');
    } finally {
      setIsLoading(false);
    }
  };

  // Cleanup audio on unmount
  useEffect(() => {
    return () => {
      if (scriptAudioRef.current) {
        scriptAudioRef.current.pause();
        scriptAudioRef.current = null;
      }
      if (audioRef.current) {
        audioRef.current.pause();
      }
    };
  }, []);

  // Show message helper
  const showMessage = (text: string, type: 'success' | 'error' | 'info' = 'info') => {
    setMessage({ text, type });
    setTimeout(() => setMessage(null), 4000);
  };

  // Generate TTS preview
  const generatePreview = async (text: string, voice: string) => {
    if (!text.trim()) {
      showMessage('Please enter text to generate', 'error');
      return;
    }

    setIsGenerating(true);
    try {
      const response = await apiFetch(`${API_BASE}/api/tts/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, voice }),
      });
      
      const data = await response.json();
      
      if (data.status === 'success') {
        setPreviewAudio(resolveAudioUrl(data.data.preview_url));
        showMessage('Audio generated successfully!', 'success');
      } else {
        showMessage(data.message || 'Failed to generate audio', 'error');
      }
    } catch (error) {
      showMessage('Error generating preview', 'error');
    } finally {
      setIsGenerating(false);
    }
  };

  // Generate and deploy single script
  const generateScriptAudio = async (script: ScriptItem) => {
    setScripts(scripts.map(s => s.id === script.id ? { ...s, isGenerating: true } : s));
    
    try {
      // Use the new endpoint that updates the database audio_url
      const response = await apiFetch(`${API_BASE}/api/tts/generate-for-script`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          script_type: script.script_type,
          text: script.text, 
          voice: script.voice || selectedVoice,
          format: 'ivr'
        }),
      });
      
      const data = await response.json();
      
      if (data.status === 'success') {
        setScripts(scripts.map(s =>
          s.id === script.id
            ? { ...s, audioUrl: data.data.url, isGenerating: false, updatedAt: 'Just now' }
            : s
        ));
        showMessage(
          data.data?.deployed_to_ivr
            ? `"${script.name}" generated and deployed to the live IVR`
            : `"${script.name}" generated (not a live IVR prompt, so not deployed)`,
          'success'
        );
      } else {
        throw new Error(data.message);
      }
    } catch (error) {
      setScripts(scripts.map(s => s.id === script.id ? { ...s, isGenerating: false } : s));
      showMessage(`Failed to generate "${script.name}"`, 'error');
    }
  };

  // Deploy all active scripts - Now syncs with TTS and deploys to FreeSWITCH
  const deployAllScripts = async () => {
    setIsDeploying(true);
    
    try {
      // Step 1: Sync scripts with TTS (generates audio and updates DB)
      showMessage('Generating TTS audio for all scripts...', 'info');
      const syncResponse = await apiFetch(`${API_BASE}/api/ivr/scripts/sync-with-tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      
      const syncData = await syncResponse.json();
      
      if (syncData.status !== 'success') {
        throw new Error('TTS sync failed');
      }

      // Step 2: Deploy to FreeSWITCH via TTS deploy endpoint
      showMessage('Deploying to FreeSWITCH...', 'info');
      
      const activeScripts = scripts.filter(s => s.isActive);
      const promptsConfig: Record<string, { text: string; voice: string }> = {};
      
      activeScripts.forEach(script => {
        promptsConfig[script.script_type] = {
          text: script.text,
          voice: script.voice || selectedVoice,
        };
      });

      const deployResponse = await apiFetch(`${API_BASE}/api/tts/ivr/deploy`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompts: promptsConfig }),
      });
      
      const deployData = await deployResponse.json();

      if (deployData.status === 'success' || deployData.status === 'partial') {
        const entries = Object.values(deployData.data || {}) as Array<{ deployed?: boolean; skipped?: boolean }>;
        const deployedCount = entries.filter(e => e.deployed).length;
        const skippedCount = entries.filter(e => e.skipped).length;
        const failedCount = entries.filter(e => !e.deployed && !e.skipped).length;
        showMessage(
          `Deployed ${deployedCount} prompt(s) to the IVR` +
            (skippedCount ? `, skipped ${skippedCount} non-IVR` : '') +
            (failedCount ? `, ${failedCount} failed` : ''),
          failedCount ? 'error' : 'success'
        );
        // Refresh scripts to show updated audio URLs
        await fetchScripts();
      } else {
        throw new Error('Deployment failed');
      }
    } catch (error) {
      showMessage('Failed to deploy IVR prompts', 'error');
    } finally {
      setIsDeploying(false);
    }
  };

  // Edit script
  const handleEdit = (script: ScriptItem) => {
    setSelectedScript(script);
    setEditForm({ 
      name: script.name, 
      text: script.text, 
      type: script.script_type, 
      voice: script.voice || selectedVoice 
    });
    setIsEditing(true);
  };

  // Save edited script to backend
  const handleSaveEdit = async () => {
    if (!editForm.name.trim() || !editForm.text.trim()) {
      showMessage('Name and text are required', 'error');
      return;
    }

    if (isEditing && selectedScript) {
      try {
        const response = await apiFetch(`${API_BASE}/api/ivr/script/${selectedScript.script_type}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: editForm.name,
            text: editForm.text,
            voice: editForm.voice,
          }),
        });

        const data = await response.json();

        if (data.status === 'success') {
          // Update local state
          setScripts(scripts.map(s => 
            s.id === selectedScript.id 
              ? { ...s, name: editForm.name, text: editForm.text, voice: editForm.voice, updatedAt: 'Just now' }
              : s
          ));
          showMessage('Script updated successfully!', 'success');
        } else {
          showMessage(data.message || 'Failed to update script', 'error');
        }
      } catch (error) {
        showMessage('Error updating script', 'error');
      }
    } else if (isCreating) {
      // For new scripts, just add to local state (would need backend API for creating new scripts)
      const newScript: ScriptItem = {
        id: Math.max(...scripts.map(s => s.id), 0) + 1,
        script_type: editForm.type,
        name: editForm.name,
        text: editForm.text,
        voice: editForm.voice,
        isActive: true,
        updatedAt: 'Just now',
      };
      setScripts([...scripts, newScript]);
      showMessage('Script created locally (deploy to save to IVR)', 'success');
    }

    setIsEditing(false);
    setIsCreating(false);
    setSelectedScript(null);
  };

  // Delete script
  const handleDelete = async (scriptId: number) => {
    if (confirm('Are you sure you want to delete this script?')) {
      // Note: Backend delete API would be needed for full implementation
      setScripts(scripts.filter(s => s.id !== scriptId));
      showMessage('Script removed from display', 'success');
    }
  };

  // Toggle script active status
  const toggleActive = async (scriptId: number) => {
    const script = scripts.find(s => s.id === scriptId);
    if (!script) return;

    const newActive = !script.isActive;
    
    try {
      const response = await apiFetch(`${API_BASE}/api/ivr/script/${script.script_type}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: newActive }),
      });

      const data = await response.json();

      if (data.status === 'success') {
        setScripts(scripts.map(s => 
          s.id === scriptId ? { ...s, isActive: newActive } : s
        ));
        showMessage(`Script ${newActive ? 'activated' : 'deactivated'}`, 'success');
      } else {
        showMessage('Failed to update status', 'error');
      }
    } catch (error) {
      showMessage('Error updating script status', 'error');
    }
  };

  return (
    <div className="space-y-6">
      {/* Message Toast */}
      {message && (
        <div className={`fixed top-4 right-4 z-50 px-4 py-3 rounded-lg shadow-lg ${
          message.type === 'success' ? 'bg-green-500 text-white' :
          message.type === 'error' ? 'bg-red-500 text-white' :
          'bg-blue-500 text-white'
        }`}>
          <div className="flex items-center gap-2">
            <span className="material-symbols-outlined">
              {message.type === 'success' ? 'check_circle' : 
               message.type === 'error' ? 'error' : 'info'}
            </span>
            <span className="text-sm font-medium">{message.text}</span>
          </div>
        </div>
      )}

      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className={`text-2xl font-semibold tracking-tight ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
              style={{ fontFamily: 'Space Grotesk, sans-serif' }}>
            Text-to-Speech Management
          </h2>
          <p className={`text-sm mt-1 ${isDarkMode ? 'text-gray-400' : 'text-[#6B7280]'}`}>
            Manage IVR prompts with on-device Piper TTS. Edit a script, preview it, then Deploy to IVR to apply it to live calls.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setIsCreating(true)}
            className="h-9 px-4 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-[13px] font-medium uppercase tracking-wide transition-colors flex items-center gap-2 rounded"
          >
            <span className="material-symbols-outlined text-[18px]">add</span>
            New Script
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className={`border-b ${isDarkMode ? 'border-gray-700' : 'border-gray-200'}`}>
        <nav className="flex gap-6">
          {[
            { id: 'scripts', label: 'IVR Scripts', icon: 'description' },
            { id: 'voices', label: 'Voice Testing', icon: 'mic' },
            { id: 'batch', label: 'Deploy to IVR', icon: 'deployed_code' },
          ].map(tab => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 pb-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.id
                  ? 'border-[#0F52BA] text-[#0F52BA]'
                  : `border-transparent ${isDarkMode ? 'text-gray-400 hover:text-white' : 'text-gray-500 hover:text-gray-700'}`
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">{tab.icon}</span>
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* Loading State */}
      {isLoading && (
        <div className={`flex items-center justify-center h-48 ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
          <span className="material-symbols-outlined animate-spin mr-2">refresh</span>
          Loading scripts from server...
        </div>
      )}

      {/* Scripts Tab */}
      {!isLoading && activeTab === 'scripts' && (
        <div className={`rounded-lg border overflow-hidden ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
          <table className="min-w-full divide-y divide-gray-200">
            <thead className={isDarkMode ? 'bg-gray-900' : 'bg-gray-50'}>
              <tr>
                <th className={`px-6 py-3 text-left text-xs font-medium uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Name</th>
                <th className={`px-6 py-3 text-left text-xs font-medium uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Type</th>
                <th className={`px-6 py-3 text-left text-xs font-medium uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Text Preview</th>
                <th className={`px-6 py-3 text-center text-xs font-medium uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Status</th>
                <th className={`px-6 py-3 text-right text-xs font-medium uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>Actions</th>
              </tr>
            </thead>
            <tbody className={`divide-y ${isDarkMode ? 'divide-gray-700' : 'divide-gray-200'}`}>
              {scripts.map(script => (
                <tr key={script.id} className={`${isDarkMode ? 'hover:bg-gray-700/50' : 'hover:bg-gray-50'}`}>
                  <td className="px-6 py-4">
                    <div className={`font-medium ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>{script.name}</div>
                    <div className={`text-xs ${isDarkMode ? 'text-gray-500' : 'text-gray-500'}`}>Updated {script.updatedAt}</div>
                  </td>
                  <td className="px-6 py-4">
                    <span className={`px-2 py-1 text-xs rounded-full ${
                      isDarkMode ? 'bg-blue-900/50 text-blue-200' : 'bg-blue-100 text-blue-700'
                    }`}>
                      {messageTypes.find(t => t.value === script.script_type)?.label || script.script_type}
                    </span>
                  </td>
                  <td className="px-6 py-4">
                    <p className={`text-sm truncate max-w-xs ${isDarkMode ? 'text-gray-300' : 'text-gray-600'}`}>
                      {script.text}
                    </p>
                    {script.audioUrl && (
                      <div className="mt-1">
                        <span className={`text-xs ${isDarkMode ? 'text-green-400' : 'text-green-600'}`}>
                          ✓ Audio generated
                        </span>
                      </div>
                    )}
                    {playingScriptId === script.id && (
                      <div className="mt-2">
                        <span className={`text-xs ${isDarkMode ? 'text-green-400' : 'text-green-600'}`}>
                          Playing system IVR audio...
                        </span>
                      </div>
                    )}
                  </td>
                  <td className="px-6 py-4 text-center">
                    <button
                      onClick={() => toggleActive(script.id)}
                      className={`w-12 h-6 rounded-full transition-colors relative ${
                        script.isActive ? 'bg-green-500' : isDarkMode ? 'bg-gray-600' : 'bg-gray-300'
                      }`}
                    >
                      <span className={`absolute top-1 left-1 w-4 h-4 bg-white rounded-full transition-transform ${
                        script.isActive ? 'translate-x-6' : 'translate-x-0'
                      }`} />
                    </button>
                  </td>
                  <td className="px-6 py-4 text-right">
                    <div className="flex items-center justify-end gap-1">
                      {/* Play Button */}
                      <button
                        onClick={async () => {
                          if (playingScriptId === script.id) {
                            scriptAudioRef.current?.pause();
                            setPlayingScriptId(null);
                          } else {
                            setPlayingScriptId(script.id);
                            try {
                              const response = await fetch(
                                `${API_BASE}/api/tts/ivr/audio/${script.script_type}?voice=${script.voice || selectedVoice}`
                              );
                              const data = await response.json();
                              
                              if (data.status === 'success') {
                                if (scriptAudioRef.current) {
                                  scriptAudioRef.current.pause();
                                }
                                const audio = new Audio(resolveAudioUrl(data.data.audio_url));
                                scriptAudioRef.current = audio;
                                
                                audio.play().catch(e => {
                                  console.error('Audio play error:', e);
                                  showMessage('Failed to play audio', 'error');
                                  setPlayingScriptId(null);
                                });
                                
                                audio.onended = () => setPlayingScriptId(null);
                                audio.onerror = () => {
                                  showMessage('Error playing audio', 'error');
                                  setPlayingScriptId(null);
                                };
                              } else {
                                showMessage('Failed to load IVR audio', 'error');
                                setPlayingScriptId(null);
                              }
                            } catch (error) {
                              console.error('Fetch error:', error);
                              showMessage('Error loading audio', 'error');
                              setPlayingScriptId(null);
                            }
                          }
                        }}
                        className={`p-1.5 rounded transition-colors ${
                          playingScriptId === script.id 
                            ? (isDarkMode ? 'text-green-400 bg-green-900/30' : 'text-green-600 bg-green-100')
                            : (isDarkMode ? 'text-green-400 hover:bg-green-900/30' : 'text-green-600 hover:bg-green-50')
                        }`}
                        title={playingScriptId === script.id ? "Stop" : "Play System IVR Audio"}
                      >
                        <span className="material-symbols-outlined">
                          {playingScriptId === script.id ? 'stop' : 'play_arrow'}
                        </span>
                      </button>
                      <button
                        onClick={() => generateScriptAudio(script)}
                        disabled={script.isGenerating}
                        className={`p-1.5 rounded ${isDarkMode ? 'text-blue-400 hover:bg-blue-900/30' : 'text-blue-600 hover:bg-blue-50'} ${script.isGenerating ? 'opacity-50' : ''}`}
                        title="Generate & deploy to live IVR"
                      >
                        <span className={`material-symbols-outlined ${script.isGenerating ? 'animate-spin' : ''}`}>
                          {script.isGenerating ? 'refresh' : 'record_voice_over'}
                        </span>
                      </button>
                      <button
                        onClick={() => handleEdit(script)}
                        className={`p-1.5 rounded ${isDarkMode ? 'text-gray-400 hover:text-white' : 'text-gray-600 hover:text-gray-900'}`}
                        title="Edit"
                      >
                        <span className="material-symbols-outlined">edit</span>
                      </button>
                      <button
                        onClick={() => handleDelete(script.id)}
                        className={`p-1.5 rounded ${isDarkMode ? 'text-red-400 hover:bg-red-900/30' : 'text-red-600 hover:bg-red-50'}`}
                        title="Delete"
                      >
                        <span className="material-symbols-outlined">delete</span>
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Voice Testing Tab */}
      {!isLoading && activeTab === 'voices' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className={`p-6 rounded-lg border ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
            <h3 className={`text-lg font-medium mb-4 ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>Test Voice</h3>
            
            <div className="space-y-4">
              <div>
                <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Select Voice
                </label>
                <select
                  value={selectedVoice}
                  onChange={(e) => setSelectedVoice(e.target.value)}
                  className={`w-full px-3 py-2 border rounded-lg text-sm ${
                    isDarkMode 
                      ? 'bg-gray-700 border-gray-600 text-white' 
                      : 'bg-white border-gray-300 text-gray-900'
                  }`}
                >
                  {voiceOptions.map(voice => (
                    <option key={voice.value} value={voice.value}>
                      {voice.label} ({voice.language})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Test Text
                </label>
                <textarea
                  value={testText}
                  onChange={(e) => setTestText(e.target.value)}
                  placeholder="Enter text to convert to speech..."
                  rows={4}
                  className={`w-full px-3 py-2 border rounded-lg text-sm ${
                    isDarkMode 
                      ? 'bg-gray-700 border-gray-600 text-white placeholder-gray-500' 
                      : 'bg-white border-gray-300 text-gray-900'
                  }`}
                />
              </div>

              <button
                onClick={() => generatePreview(testText, selectedVoice)}
                disabled={isGenerating || !testText.trim()}
                className="w-full py-2 bg-[#0F52BA] hover:bg-[#0A3d8F] disabled:opacity-50 text-white font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
              >
                <span className={`material-symbols-outlined ${isGenerating ? 'animate-spin' : ''}`}>
                  {isGenerating ? 'refresh' : 'record_voice_over'}
                </span>
                {isGenerating ? 'Generating...' : 'Generate Preview'}
              </button>
            </div>
          </div>

          <div className={`p-6 rounded-lg border ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
            <h3 className={`text-lg font-medium mb-4 ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>Preview Player</h3>
            
            {previewAudio ? (
              <div className="space-y-4">
                <audio
                  ref={audioRef}
                  controls
                  className="w-full"
                  src={previewAudio}
                />
                <div className={`p-3 rounded text-sm ${isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-50 text-gray-600'}`}>
                  <p><strong>Voice:</strong> {voiceOptions.find(v => v.value === selectedVoice)?.label}</p>
                  <p><strong>Format:</strong> Web Preview (PCM WAV)</p>
                  <p className="text-xs mt-1 opacity-75">Audio expires in 5 minutes</p>
                </div>
              </div>
            ) : (
              <div className={`flex flex-col items-center justify-center h-48 rounded-lg border-2 border-dashed ${
                isDarkMode ? 'border-gray-600 text-gray-500' : 'border-gray-300 text-gray-400'
              }`}>
                <span className="material-symbols-outlined text-4xl mb-2">headphones</span>
                <p className="text-sm">Generate audio to see preview</p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Batch Deploy Tab */}
      {!isLoading && activeTab === 'batch' && (
        <div className={`p-6 rounded-lg border ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'}`}>
          <h3 className={`text-lg font-medium mb-4 ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>Deploy to IVR System</h3>
          
          <div className="space-y-4">
            <div className={`p-4 rounded-lg ${isDarkMode ? 'bg-gray-700/50' : 'bg-gray-50'}`}>
              <div className="flex items-center justify-between mb-2">
                <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>Active Scripts</span>
                <span className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                  {scripts.filter(s => s.isActive).length} scripts
                </span>
              </div>
              <div className="text-sm space-y-1">
                {scripts.filter(s => s.isActive).map(script => (
                  <div key={script.id} className={`flex items-center gap-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-600'}`}>
                    <span className="material-symbols-outlined text-[16px]">check_circle</span>
                    {script.name}
                  </div>
                ))}
              </div>
            </div>

            <div className={`p-4 rounded-lg border ${isDarkMode ? 'border-blue-700/50 bg-blue-900/20' : 'border-blue-200 bg-blue-50'}`}>
              <div className="flex items-start gap-3">
                <span className={`material-symbols-outlined ${isDarkMode ? 'text-blue-400' : 'text-blue-600'}`}>info</span>
                <div>
                  <p className={`text-sm font-medium ${isDarkMode ? 'text-blue-300' : 'text-blue-800'}`}>Deployment Process</p>
                  <p className={`text-sm mt-1 ${isDarkMode ? 'text-blue-400' : 'text-blue-600'}`}>
                    1. Renders each active script with on-device Piper TTS (8 kHz mono)<br/>
                    2. Writes the WAVs into the FreeSWITCH sounds directory<br/>
                    3. The IVR plays the new audio on the next call — no restart needed<br/>
                    Note: only prompts used by the dialplan are deployed; others are skipped.
                  </p>
                </div>
              </div>
            </div>

            <div className={`p-4 rounded-lg ${isDarkMode ? 'bg-gray-700/50' : 'bg-gray-50'}`}>
              <div className="flex items-center justify-between">
                <div>
                  <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>Ready to Deploy</span>
                  <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                    Deploy all active scripts to the IVR system
                  </p>
                </div>
                <button
                  onClick={deployAllScripts}
                  disabled={isDeploying}
                  className="px-6 py-2 bg-green-600 hover:bg-green-700 disabled:opacity-50 text-white font-medium rounded-lg transition-colors flex items-center gap-2"
                >
                  <span className={`material-symbols-outlined ${isDeploying ? 'animate-spin' : ''}`}>
                    {isDeploying ? 'refresh' : 'rocket_launch'}
                  </span>
                  {isDeploying ? 'Deploying...' : 'Deploy to IVR'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Edit/Create Modal */}
      {(isEditing || isCreating) && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div 
            className="absolute inset-0 bg-black/50 backdrop-blur-sm"
            onClick={() => { setIsEditing(false); setIsCreating(false); }}
          />
          <div className={`relative w-full max-w-lg rounded-lg shadow-xl ${isDarkMode ? 'bg-gray-800 border border-gray-700' : 'bg-white'}`}>
            <div className={`flex items-center justify-between px-6 py-4 border-b ${isDarkMode ? 'border-gray-700' : 'border-gray-200'}`}>
              <h3 className={`text-lg font-semibold ${isDarkMode ? 'text-white' : 'text-gray-900'}`}>
                {isCreating ? 'Create New Script' : 'Edit Script'}
              </h3>
              <button
                onClick={() => { setIsEditing(false); setIsCreating(false); }}
                className={`p-1 rounded ${isDarkMode ? 'text-gray-400 hover:text-white' : 'text-gray-500 hover:text-gray-700'}`}
              >
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            
            <div className="p-6 space-y-4">
              <div>
                <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Script Name
                </label>
                <input
                  type="text"
                  value={editForm.name}
                  onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                  className={`w-full px-3 py-2 border rounded-lg text-sm ${
                    isDarkMode 
                      ? 'bg-gray-700 border-gray-600 text-white' 
                      : 'bg-white border-gray-300'
                  }`}
                />
              </div>

              {isCreating && (
                <div>
                  <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                    Message Type
                  </label>
                  <select
                    value={editForm.type}
                    onChange={(e) => setEditForm({ ...editForm, type: e.target.value })}
                    className={`w-full px-3 py-2 border rounded-lg text-sm ${
                      isDarkMode 
                        ? 'bg-gray-700 border-gray-600 text-white' 
                        : 'bg-white border-gray-300'
                    }`}
                  >
                    {messageTypes.map(type => (
                      <option key={type.value} value={type.value}>{type.label}</option>
                    ))}
                  </select>
                </div>
              )}

              <div>
                <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Voice
                </label>
                <select
                  value={editForm.voice}
                  onChange={(e) => setEditForm({ ...editForm, voice: e.target.value })}
                  className={`w-full px-3 py-2 border rounded-lg text-sm ${
                    isDarkMode 
                      ? 'bg-gray-700 border-gray-600 text-white' 
                      : 'bg-white border-gray-300'
                  }`}
                >
                  {voiceOptions.map(voice => (
                    <option key={voice.value} value={voice.value}>{voice.label}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className={`block text-sm font-medium mb-2 ${isDarkMode ? 'text-gray-300' : 'text-gray-700'}`}>
                  Script Text
                </label>
                <textarea
                  value={editForm.text}
                  onChange={(e) => setEditForm({ ...editForm, text: e.target.value })}
                  rows={4}
                  className={`w-full px-3 py-2 border rounded-lg text-sm ${
                    isDarkMode 
                      ? 'bg-gray-700 border-gray-600 text-white' 
                      : 'bg-white border-gray-300'
                  }`}
                />
              </div>

              <div className="flex justify-end gap-3 pt-4">
                <button
                  onClick={() => { setIsEditing(false); setIsCreating(false); }}
                  className={`px-4 py-2 text-sm font-medium rounded-lg ${
                    isDarkMode ? 'text-gray-300 hover:text-white' : 'text-gray-700 hover:text-gray-900'
                  }`}
                >
                  Cancel
                </button>
                <button
                  onClick={handleSaveEdit}
                  className="px-4 py-2 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-sm font-medium rounded-lg"
                >
                  {isCreating ? 'Create Script' : 'Save Changes'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
