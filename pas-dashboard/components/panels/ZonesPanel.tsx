'use client';

import React, { useState, useMemo, useEffect } from 'react';
import { Zone, ZoneFormValues } from '@/types';
import AddZoneModal from '../modals/AddZoneModal';
import EditZoneModal from '../modals/EditZoneModal';
import { updateZone, deleteZone } from '@/lib/api';

interface ZonesPanelProps {
  zones: Zone[];
  isLoading: boolean;
  isDarkMode?: boolean;
  onAddZone: (values: ZoneFormValues) => Promise<boolean>;
  onRefresh: () => void;
}

type FilterType = 'all' | 'active' | 'inactive';

// Generate consistent color from zone name
function getZoneColor(zoneName: string, isDarkMode: boolean): string {
  const colors = [
    isDarkMode ? 'from-blue-900/50 to-blue-800/30 border-blue-700' : 'from-blue-50 to-blue-100/50 border-blue-200',
    isDarkMode ? 'from-emerald-900/50 to-emerald-800/30 border-emerald-700' : 'from-emerald-50 to-emerald-100/50 border-emerald-200',
    isDarkMode ? 'from-purple-900/50 to-purple-800/30 border-purple-700' : 'from-purple-50 to-purple-100/50 border-purple-200',
    isDarkMode ? 'from-orange-900/50 to-orange-800/30 border-orange-700' : 'from-orange-50 to-orange-100/50 border-orange-200',
    isDarkMode ? 'from-teal-900/50 to-teal-800/30 border-teal-700' : 'from-teal-50 to-teal-100/50 border-teal-200',
    isDarkMode ? 'from-pink-900/50 to-pink-800/30 border-pink-700' : 'from-pink-50 to-pink-100/50 border-pink-200',
  ];
  let hash = 0;
  for (let i = 0; i < zoneName.length; i++) {
    hash = zoneName.charCodeAt(i) + ((hash << 5) - hash);
  }
  return colors[Math.abs(hash) % colors.length];
}

export default function ZonesPanel({ zones, isLoading, isDarkMode = false, onAddZone, onRefresh }: ZonesPanelProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [filter, setFilter] = useState<FilterType>('all');
  const [showModal, setShowModal] = useState(false);
  const [editingZone, setEditingZone] = useState<Zone | null>(null);
  const [hoveredZoneId, setHoveredZoneId] = useState<number | null>(null);
  const [updatingZoneId, setUpdatingZoneId] = useState<number | null>(null);
  const [localZones, setLocalZones] = useState<Zone[]>(zones);
  const [message, setMessage] = useState<{ text: string; type: 'success' | 'error' } | null>(null);

  // Sync local zones with props
  useEffect(() => {
    setLocalZones(zones);
  }, [zones]);

  const showMessage = (text: string, type: 'success' | 'error' = 'success') => {
    setMessage({ text, type });
    setTimeout(() => setMessage(null), 3000);
  };

  const handleToggleZone = async (zone: Zone) => {
    setUpdatingZoneId(zone.id);
    try {
      const newStatus = !zone.is_active;
      const result = await updateZone(zone.id, { is_active: newStatus });
      
      if (result.status === 'success') {
        // Update local state
        setLocalZones(prev => prev.map(z => 
          z.id === zone.id ? { ...z, is_active: newStatus } : z
        ));
        showMessage(`Zone ${newStatus ? 'activated' : 'deactivated'} successfully`);
      } else {
        showMessage(result.message || 'Failed to update zone', 'error');
      }
    } catch (err) {
      showMessage('Error updating zone', 'error');
    } finally {
      setUpdatingZoneId(null);
    }
  };

  const handleDeleteZone = async (zoneId: number) => {
    if (!confirm('Are you sure you want to delete this zone?')) return;
    
    try {
      const result = await deleteZone(zoneId);
      if (result.status === 'success') {
        setLocalZones(prev => prev.filter(z => z.id !== zoneId));
        showMessage('Zone deleted successfully');
        onRefresh();
      } else {
        showMessage(result.message || 'Failed to delete zone', 'error');
      }
    } catch (err) {
      showMessage('Error deleting zone', 'error');
    }
  };

  const handleEditZone = async (id: number, values: ZoneFormValues): Promise<boolean> => {
    try {
      const result = await updateZone(id, values);
      if (result.status === 'success') {
        setLocalZones(prev => prev.map(z =>
          z.id === id ? { ...z, ...values } : z
        ));
        showMessage('Zone updated successfully');
        onRefresh();
        return true;
      } else {
        showMessage(result.message || 'Failed to update zone', 'error');
        return false;
      }
    } catch (err) {
      showMessage('Error updating zone', 'error');
      return false;
    }
  };

  // Filter zones based on search and filter
  const filteredZones = useMemo(() => {
    let result = localZones;
    
    // Apply status filter
    if (filter === 'active') {
      result = result.filter(z => z.is_active);
    } else if (filter === 'inactive') {
      result = result.filter(z => !z.is_active);
    }
    
    // Apply search
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      result = result.filter(zone => 
        zone.zone_name.toLowerCase().includes(query) ||
        zone.zone_number.toLowerCase().includes(query) ||
        zone.id.toString().includes(query)
      );
    }
    
    return result;
  }, [localZones, searchQuery, filter]);

  const getStatusBadge = (isActive: boolean) => {
    if (isActive) {
      return (
        <div className="flex items-center gap-1.5">
          <span className="w-2 h-2 rounded-full bg-emerald-500" />
          <span className={`text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-emerald-400' : 'text-emerald-600'}`}>
            Online
          </span>
        </div>
      );
    }
    return (
      <div className="flex items-center gap-1.5">
        <span className="w-2 h-2 rounded-full bg-slate-400" />
        <span className={`text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
          Offline
        </span>
      </div>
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
    <>
      {/* Message Toast */}
      {message && (
        <div className={`fixed top-4 right-4 z-50 px-4 py-3 rounded-lg shadow-lg ${
          message.type === 'success' ? 'bg-green-500 text-white' : 'bg-red-500 text-white'
        }`}>
          <div className="flex items-center gap-2">
            <span className="material-symbols-outlined">
              {message.type === 'success' ? 'check_circle' : 'error'}
            </span>
            <span className="text-sm font-medium">{message.text}</span>
          </div>
        </div>
      )}

      {/* Header Section */}
      <div className="mb-8">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
          <div>
            <h2 
              className={`text-2xl font-bold tracking-tight ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
              style={{ fontFamily: 'Space Grotesk, sans-serif' }}
            >
              Zone Management
            </h2>
            <p className={`text-sm mt-1 max-w-2xl ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
              Configure and monitor audio broadcast zones across the facility.
            </p>
          </div>
          <button
            onClick={() => setShowModal(true)}
            className="bg-[#0F52BA] hover:bg-[#0A3d8F] text-white px-5 py-2.5 rounded font-bold flex items-center justify-center gap-2 shadow-sm transition-all active:scale-95"
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            <span className="material-symbols-outlined text-lg">add_circle</span>
            <span>Add Zone</span>
          </button>
        </div>

        {/* Filters & Search */}
        <div className="flex flex-col lg:flex-row gap-4 items-center">
          <div className="relative flex-1 w-full">
            <span className={`material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-xl ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
              search
            </span>
            <input
              type="text"
              placeholder="Search by zone name or number..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className={`w-full pl-10 pr-4 py-2 border rounded focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] outline-none transition-all placeholder:text-gray-400 text-sm ${
                isDarkMode 
                  ? 'bg-gray-800 border-gray-700 text-white' 
                  : 'bg-white border-slate-200 text-slate-900'
              }`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            />
          </div>
          
          <div className="flex gap-2 w-full lg:w-auto overflow-x-auto pb-1 lg:pb-0">
            <button
              onClick={() => setFilter('all')}
              className={`px-4 py-2 text-sm font-medium rounded whitespace-nowrap transition-all ${
                filter === 'all'
                  ? 'bg-[#0F52BA] text-white'
                  : isDarkMode
                    ? 'bg-gray-800 border border-gray-700 text-gray-300 hover:border-gray-600'
                    : 'bg-white border border-slate-200 text-slate-600 hover:border-slate-300'
              }`}
            >
              All Zones
            </button>
            <button
              onClick={() => setFilter('active')}
              className={`px-4 py-2 text-sm font-medium rounded whitespace-nowrap transition-all ${
                filter === 'active'
                  ? 'bg-[#0F52BA] text-white'
                  : isDarkMode
                    ? 'bg-gray-800 border border-gray-700 text-gray-300 hover:border-gray-600'
                    : 'bg-white border border-slate-200 text-slate-600 hover:border-slate-300'
              }`}
            >
              Online
            </button>
            <button
              onClick={() => setFilter('inactive')}
              className={`px-4 py-2 text-sm font-medium rounded whitespace-nowrap transition-all ${
                filter === 'inactive'
                  ? 'bg-[#0F52BA] text-white'
                  : isDarkMode
                    ? 'bg-gray-800 border border-gray-700 text-gray-300 hover:border-gray-600'
                    : 'bg-white border border-slate-200 text-slate-600 hover:border-slate-300'
              }`}
            >
              Offline
            </button>
          </div>
        </div>
      </div>

      {/* Zones Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
        {filteredZones.map((zone) => (
          <div
            key={zone.id}
            className={`rounded shadow-sm hover:shadow-md transition-all group border ${
              isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-slate-200'
            }`}
            onMouseEnter={() => setHoveredZoneId(zone.id)}
            onMouseLeave={() => setHoveredZoneId(null)}
          >
            <div className="p-5">
              {/* Header */}
              <div className="flex justify-between items-start mb-4">
                <div>
                  <h3 className={`font-bold text-lg ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>
                    {zone.zone_name}
                  </h3>
                  <div className="mt-1">
                    {getStatusBadge(zone.is_active)}
                  </div>
                </div>
                <div className={`flex gap-1 transition-opacity ${hoveredZoneId === zone.id ? 'opacity-100' : 'opacity-0'}`}>
                  <button 
                    onClick={(e) => {
                      e.stopPropagation();
                      setEditingZone(zone);
                    }}
                    className={`p-1.5 rounded transition-colors ${
                      isDarkMode 
                        ? 'hover:bg-gray-700 text-gray-400 hover:text-[#0F52BA]' 
                        : 'hover:bg-slate-100 text-slate-400 hover:text-[#0F52BA]'
                    }`}
                    title="Edit Zone"
                  >
                    <span className="material-symbols-outlined text-xl">edit</span>
                  </button>
                  <button 
                    onClick={(e) => {
                      e.stopPropagation();
                      handleDeleteZone(zone.id);
                    }}
                    className={`p-1.5 rounded transition-colors ${
                      isDarkMode 
                        ? 'hover:bg-gray-700 text-gray-400 hover:text-red-400' 
                        : 'hover:bg-slate-100 text-slate-400 hover:text-red-500'
                    }`}
                    title="Delete Zone"
                  >
                    <span className="material-symbols-outlined text-xl">delete</span>
                  </button>
                </div>
              </div>

              {/* Zone Details */}
              <div className={`space-y-3 mb-6 ${isDarkMode ? 'text-gray-300' : 'text-slate-600'}`}>
                <div className="flex items-center justify-between text-sm">
                  <span className={isDarkMode ? 'text-gray-400' : 'text-slate-500'}>Zone Number</span>
                  <span className="font-medium font-mono text-[#0F52BA]">{zone.zone_number}</span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className={isDarkMode ? 'text-gray-400' : 'text-slate-500'}>Zone ID</span>
                  <span className="font-medium">#{zone.id}</span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className={isDarkMode ? 'text-gray-400' : 'text-slate-500'}>Client</span>
                  <span className="font-medium">{zone.client_name || `Client #${zone.client_id}`}</span>
                </div>
                <div className="flex items-center justify-between text-sm">
                  <span className={isDarkMode ? 'text-gray-400' : 'text-slate-500'}>Amplifier</span>
                  {/* Multicast is not offered in the UI; the MCAST badge only appears
                      if a zone was configured that way through the API directly. */}
                  {(zone.broadcast_mode || 'rtp_unicast') === 'rtp_multicast' ? (
                    <span className={`px-2 py-0.5 rounded text-xs font-semibold font-mono ${
                      isDarkMode ? 'bg-amber-900/40 text-amber-300' : 'bg-amber-50 text-amber-700'
                    }`} title={`Multicast RTP to ${zone.rtp_address}:${zone.rtp_port || 5004} (API-configured)`}>
                      MCAST {zone.rtp_address}:{zone.rtp_port || 5004}
                    </span>
                  ) : (
                    <span className={`px-2 py-0.5 rounded text-xs font-semibold font-mono ${
                      isDarkMode ? 'bg-blue-900/40 text-blue-300' : 'bg-blue-50 text-blue-700'
                    }`} title={`RTP stream direct to the amp at ${zone.ip_address || '?'}:${zone.rtp_port || 5004} (engine: ${zone.rtp_sender || 'auto'})`}>
                      RTP {zone.ip_address || '?'}:{zone.rtp_port || 5004}
                    </span>
                  )}
                </div>
              </div>

              {/* Footer with Status Toggle */}
              <div className={`flex items-center justify-between pt-4 border-t ${
                isDarkMode ? 'border-gray-700' : 'border-slate-100'
              }`}>
                <div className="flex items-center gap-2">
                  {zone.is_active ? (
                    <>
                      <span className={`material-symbols-outlined ${isDarkMode ? 'text-emerald-400' : 'text-emerald-500'}`}>
                        check_circle
                      </span>
                      <span className={`text-xs font-semibold uppercase tracking-tight ${isDarkMode ? 'text-emerald-400' : 'text-emerald-600'}`}>
                        Active
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="material-symbols-outlined text-slate-400">cancel</span>
                      <span className={`text-xs font-semibold uppercase tracking-tight ${isDarkMode ? 'text-slate-400' : 'text-slate-500'}`}>
                        Inactive
                      </span>
                    </>
                  )}
                </div>
                
                {/* Toggle Switch */}
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    handleToggleZone(zone);
                  }}
                  disabled={updatingZoneId === zone.id}
                  className={`relative inline-flex items-center w-11 h-6 rounded-full transition-colors ${
                    zone.is_active 
                      ? 'bg-[#0F52BA]' 
                      : isDarkMode ? 'bg-gray-600' : 'bg-slate-300'
                  } ${updatingZoneId === zone.id ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
                >
                  <span className={`inline-block w-5 h-5 bg-white rounded-full transition-transform ${
                    zone.is_active ? 'translate-x-6' : 'translate-x-0.5'
                  }`} />
                </button>
              </div>
            </div>
          </div>
        ))}

        {/* Add New Zone Placeholder Card */}
        <button
          onClick={() => setShowModal(true)}
          className={`rounded border-2 border-dashed flex flex-col items-center justify-center p-8 group cursor-pointer transition-all min-h-[220px] ${
            isDarkMode 
              ? 'border-gray-600 hover:border-[#0F52BA] hover:bg-gray-800/50' 
              : 'border-slate-300 hover:border-[#0F52BA] hover:bg-slate-50'
          }`}
        >
          <div className={`size-12 rounded-full flex items-center justify-center mb-4 transition-all ${
            isDarkMode 
              ? 'bg-gray-700 group-hover:bg-[#0F52BA] text-gray-400 group-hover:text-white' 
              : 'bg-slate-100 group-hover:bg-[#0F52BA] text-slate-500 group-hover:text-white'
          }`}>
            <span className="material-symbols-outlined">add</span>
          </div>
          <p className={`font-bold ${isDarkMode ? 'text-gray-300' : 'text-slate-600'}`}>Add New Zone</p>
          <p className={`text-xs text-center mt-2 px-6 ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`}>
            Define a new area for targeted audio broadcasting.
          </p>
        </button>
      </div>

      {/* Empty State */}
      {filteredZones.length === 0 && (
        <div className={`text-center py-16 ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>
          <span className="material-symbols-outlined text-6xl mb-4 block">location_off</span>
          <p className="text-lg font-medium">No zones found</p>
          <p className="text-sm mt-1">Try adjusting your search or filters</p>
        </div>
      )}

      {/* Add Zone Modal */}
      {showModal && (
        <AddZoneModal
          isOpen={showModal}
          onClose={() => setShowModal(false)}
          onSubmit={onAddZone}
          isDarkMode={isDarkMode}
        />
      )}

      {/* Edit Zone Modal */}
      <EditZoneModal
        isOpen={!!editingZone}
        onClose={() => setEditingZone(null)}
        onSubmit={handleEditZone}
        zone={editingZone}
        isDarkMode={isDarkMode}
      />
    </>
  );
}
