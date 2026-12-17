'use client';

import React, { useState, useMemo } from 'react';
import { Passkey } from '@/types';
import AddUserModal from '../modals/AddUserModal';
import EditUserModal from '../modals/EditUserModal';
import { updatePasskey, deletePasskey } from '@/lib/api';

interface UsersPanelProps {
  users: Passkey[];
  isLoading: boolean;
  isDarkMode?: boolean;
  onAddUser: (name: string, passkey: string) => Promise<boolean>;
  onRefresh: () => void;
}

// Generate initials from name
function getInitials(name: string): string {
  return name
    .split(' ')
    .map(n => n[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

// Generate consistent color from name
function getAvatarColor(name: string, isDarkMode: boolean): string {
  const colors = [
    isDarkMode ? 'bg-blue-900/50 text-blue-300 border-blue-700' : 'bg-blue-100 text-blue-700 border-blue-200',
    isDarkMode ? 'bg-purple-900/50 text-purple-300 border-purple-700' : 'bg-purple-100 text-purple-700 border-purple-200',
    isDarkMode ? 'bg-teal-900/50 text-teal-300 border-teal-700' : 'bg-teal-100 text-teal-700 border-teal-200',
    isDarkMode ? 'bg-orange-900/50 text-orange-300 border-orange-700' : 'bg-orange-100 text-orange-700 border-orange-200',
    isDarkMode ? 'bg-pink-900/50 text-pink-300 border-pink-700' : 'bg-pink-100 text-pink-700 border-pink-200',
    isDarkMode ? 'bg-gray-700 text-gray-300 border-gray-600' : 'bg-gray-100 text-gray-700 border-gray-200',
  ];
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  return colors[Math.abs(hash) % colors.length];
}

export default function UsersPanel({ users, isLoading, isDarkMode = false, onAddUser, onRefresh }: UsersPanelProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [showAddModal, setShowAddModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [selectedUser, setSelectedUser] = useState<Passkey | null>(null);
  const [hoveredUserId, setHoveredUserId] = useState<number | null>(null);
  const [actionMessage, setActionMessage] = useState<{ text: string; type: 'success' | 'error' } | null>(null);

  // Filter users based on search
  const filteredUsers = useMemo(() => {
    if (!searchQuery) return users;
    const query = searchQuery.toLowerCase();
    return users.filter(user => 
      user.name.toLowerCase().includes(query) ||
      user.id.toString().includes(query)
    );
  }, [users, searchQuery]);

  // Show action message
  const showMessage = (text: string, type: 'success' | 'error' = 'success') => {
    setActionMessage({ text, type });
    setTimeout(() => setActionMessage(null), 3000);
  };

  // Handle edit click
  const handleEditClick = (user: Passkey) => {
    setSelectedUser(user);
    setShowEditModal(true);
  };

  // Handle delete click
  const handleDeleteClick = (user: Passkey) => {
    setSelectedUser(user);
    setShowDeleteConfirm(true);
  };

  // Handle update user
  const handleUpdateUser = async (id: number, updates: { name?: string; passkey?: string }): Promise<boolean> => {
    try {
      const result = await updatePasskey(id, updates);
      if (result.status === 'success') {
        showMessage('User updated successfully!', 'success');
        onRefresh();
        return true;
      } else {
        showMessage(result.message || 'Failed to update user', 'error');
        return false;
      }
    } catch (err) {
      showMessage('Error updating user', 'error');
      return false;
    }
  };

  // Handle confirm delete
  const handleConfirmDelete = async () => {
    if (!selectedUser) return;
    
    try {
      const result = await deletePasskey(selectedUser.id);
      if (result.status === 'success') {
        showMessage('User access revoked successfully!', 'success');
        onRefresh();
      } else {
        showMessage(result.message || 'Failed to revoke access', 'error');
      }
    } catch (err) {
      showMessage('Error revoking access', 'error');
    } finally {
      setShowDeleteConfirm(false);
      setSelectedUser(null);
    }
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
      {/* Action Message Toast */}
      {actionMessage && (
        <div className={`fixed top-4 right-4 z-50 px-4 py-3 rounded-lg shadow-lg transition-all ${
          actionMessage.type === 'success' 
            ? 'bg-green-500 text-white' 
            : 'bg-red-500 text-white'
        }`}>
          <div className="flex items-center gap-2">
            <span className="material-symbols-outlined">
              {actionMessage.type === 'success' ? 'check_circle' : 'error'}
            </span>
            <span className="text-sm font-medium">{actionMessage.text}</span>
          </div>
        </div>
      )}

      {/* Header Section */}
      <div className="mb-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 mb-6">
          <div>
            <h2 
              className={`text-2xl font-semibold tracking-tight ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}
              style={{ fontFamily: 'Space Grotesk, sans-serif' }}
            >
              User Management
            </h2>
            <p className={`text-sm mt-1 ${isDarkMode ? 'text-gray-400' : 'text-[#6B7280]'}`}>
              Manage personnel access and broadcasting permissions.
            </p>
          </div>
          <button
            onClick={() => setShowAddModal(true)}
            className="h-9 px-4 bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-[13px] font-medium uppercase tracking-wide transition-colors flex items-center justify-center gap-2 rounded shadow-sm"
            style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
          >
            <span className="material-symbols-outlined text-[18px]">add</span>
            Add User
          </button>
        </div>

        {/* Filters & Search */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="relative w-full sm:w-[320px] group">
            <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
              <span className={`material-symbols-outlined text-[20px] ${isDarkMode ? 'text-gray-500' : 'text-gray-400'}`}>search</span>
            </div>
            <input
              type="text"
              placeholder="Search by name or ID..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className={`block w-full pl-10 pr-3 py-2 border rounded text-sm placeholder:text-gray-400 focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/20 focus:border-[#0F52BA] transition-shadow ${
                isDarkMode 
                  ? 'bg-gray-800 border-gray-700 text-white' 
                  : 'bg-white border-gray-200 text-[#111827]'
              }`}
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            />
          </div>
          
          <div className="flex items-center gap-2">
            <button 
              onClick={onRefresh}
              className={`flex items-center gap-2 px-3 py-2 border rounded text-sm font-medium transition-colors ${
                isDarkMode 
                  ? 'border-gray-700 bg-gray-800 text-gray-300 hover:text-white' 
                  : 'border-gray-200 bg-white text-gray-600 hover:text-gray-900'
              }`}
            >
              <span className="material-symbols-outlined text-[18px]">refresh</span>
              Refresh
            </button>
          </div>
        </div>
      </div>

      {/* Data Table */}
      <div className={`rounded-md border shadow-sm overflow-hidden flex flex-col ${
        isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'
      }`}>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className={isDarkMode ? 'bg-gray-900' : 'bg-gray-50'}>
              <tr>
                <th scope="col" className={`px-6 py-3 text-left text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`} style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>Name</th>
                <th scope="col" className={`px-6 py-3 text-left text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`} style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>Access PIN</th>
                <th scope="col" className={`px-6 py-3 text-left text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`} style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>Role</th>
                <th scope="col" className={`px-6 py-3 text-left text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`} style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>Status</th>
                <th scope="col" className={`px-6 py-3 text-right text-[11px] font-bold uppercase tracking-wider ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`} style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>Actions</th>
              </tr>
            </thead>
            <tbody className={`divide-y ${isDarkMode ? 'divide-gray-700' : 'divide-gray-200'}`}>
              {filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan={5} className={`px-6 py-12 text-center ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>
                    <span className="material-symbols-outlined text-4xl mb-2 block">person_off</span>
                    <p className="text-sm">No users found</p>
                  </td>
                </tr>
              ) : (
                filteredUsers.map((user) => (
                  <tr 
                    key={user.id} 
                    className={`transition-colors group ${isDarkMode ? 'hover:bg-gray-700/50' : 'hover:bg-gray-50'}`}
                    onMouseEnter={() => setHoveredUserId(user.id)}
                    onMouseLeave={() => setHoveredUserId(null)}
                  >
                    {/* Name */}
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className="flex items-center">
                        <div className={`flex-shrink-0 h-9 w-9 rounded-full flex items-center justify-center text-xs font-bold border ${getAvatarColor(user.name, isDarkMode)}`} style={{ fontFamily: 'JetBrains Mono, monospace' }}>
                          {getInitials(user.name)}
                        </div>
                        <div className="ml-3">
                          <div className={`text-sm font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>{user.name}</div>
                          <div className={`text-xs ${isDarkMode ? 'text-gray-400' : 'text-gray-500'}`}>ID: #{user.id}</div>
                        </div>
                      </div>
                    </td>

                    {/* PIN with hover reveal */}
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className={`inline-flex items-center px-2.5 py-1 rounded border transition-all ${
                        isDarkMode 
                          ? 'bg-gray-900 border-gray-600 group-hover:border-gray-500' 
                          : 'bg-gray-50 border-gray-200 group-hover:bg-white group-hover:border-gray-300'
                      }`}>
                        <span className="font-mono text-[13px]" style={{ fontFamily: 'JetBrains Mono, monospace' }}>
                          {hoveredUserId === user.id ? (
                            <span className={isDarkMode ? 'text-white' : 'text-[#111827]'}>{user.passkey || '••••'}</span>
                          ) : (
                            <span className={isDarkMode ? 'text-gray-500 tracking-widest' : 'text-gray-400 tracking-widest'}>••••</span>
                          )}
                        </span>
                      </div>
                    </td>

                    {/* Role */}
                    <td className="px-6 py-4 whitespace-nowrap">
                      <span className={`px-2.5 py-1 inline-flex text-xs leading-5 font-semibold rounded-full border ${
                        isDarkMode 
                          ? 'bg-blue-900/50 text-blue-200 border-blue-700' 
                          : 'bg-blue-50 text-blue-700 border-blue-100'
                      }`}>
                        Broadcaster
                      </span>
                    </td>

                    {/* Status */}
                    <td className="px-6 py-4 whitespace-nowrap">
                      <div className="flex items-center gap-1.5">
                        <span className={`w-2 h-2 rounded-full ${user.is_active ? 'bg-emerald-500' : 'bg-gray-400'}`} />
                        <span className={`text-sm ${isDarkMode ? 'text-gray-300' : 'text-gray-600'}`}>
                          {user.is_active ? 'Active' : 'Inactive'}
                        </span>
                      </div>
                    </td>

                    {/* Actions */}
                    <td className="px-6 py-4 whitespace-nowrap text-right">
                      <div className={`flex items-center justify-end gap-1 transition-opacity ${
                        hoveredUserId === user.id ? 'opacity-100' : 'opacity-0'
                      }`}>
                        <button 
                          onClick={() => handleEditClick(user)}
                          className={`p-1.5 rounded transition-colors ${
                            isDarkMode 
                              ? 'text-gray-400 hover:text-[#0F52BA] hover:bg-blue-900/30' 
                              : 'text-gray-400 hover:text-[#0F52BA] hover:bg-blue-50'
                          }`}
                          title="Edit User"
                        >
                          <span className="material-symbols-outlined text-[20px]">edit</span>
                        </button>
                        <button 
                          onClick={() => handleDeleteClick(user)}
                          className={`p-1.5 rounded transition-colors ${
                            isDarkMode 
                              ? 'text-gray-400 hover:text-red-400 hover:bg-red-900/30' 
                              : 'text-gray-400 hover:text-red-600 hover:bg-red-50'
                          }`}
                          title="Revoke Access"
                        >
                          <span className="material-symbols-outlined text-[20px]">delete</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className={`px-4 py-3 flex items-center justify-between border-t ${
          isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-gray-200'
        }`}>
          <div className="hidden sm:flex-1 sm:flex sm:items-center sm:justify-between">
            <div>
              <p className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-gray-600'}`}>
                Showing <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>1</span> to <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>{filteredUsers.length}</span> of <span className={`font-medium ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>{users.length}</span> results
              </p>
            </div>
            <div>
              <nav className="relative z-0 inline-flex rounded-md shadow-sm -space-x-px">
                <button className={`relative inline-flex items-center px-2 py-2 rounded-l-md border text-sm font-medium ${
                  isDarkMode 
                    ? 'border-gray-700 bg-gray-800 text-gray-400 hover:bg-gray-700' 
                    : 'border-gray-300 bg-white text-gray-500 hover:bg-gray-50'
                }`}>
                  <span className="material-symbols-outlined text-[16px]">chevron_left</span>
                </button>
                <button className={`relative inline-flex items-center px-4 py-2 border text-sm font-medium ${
                  isDarkMode 
                    ? 'z-10 bg-[#0F52BA]/20 border-[#0F52BA] text-[#0F52BA]' 
                    : 'z-10 bg-blue-50 border-[#0F52BA] text-[#0F52BA]'
                }`}>
                  1
                </button>
                <button className={`relative inline-flex items-center px-2 py-2 rounded-r-md border text-sm font-medium ${
                  isDarkMode 
                    ? 'border-gray-700 bg-gray-800 text-gray-400 hover:bg-gray-700' 
                    : 'border-gray-300 bg-white text-gray-500 hover:bg-gray-50'
                }`}>
                  <span className="material-symbols-outlined text-[16px]">chevron_right</span>
                </button>
              </nav>
            </div>
          </div>
        </div>
      </div>

      {/* Add User Modal */}
      {showAddModal && (
        <AddUserModal
          isOpen={showAddModal}
          onClose={() => setShowAddModal(false)}
          onSubmit={onAddUser}
          isDarkMode={isDarkMode}
        />
      )}

      {/* Edit User Modal */}
      {showEditModal && (
        <EditUserModal
          isOpen={showEditModal}
          onClose={() => {
            setShowEditModal(false);
            setSelectedUser(null);
          }}
          onSubmit={handleUpdateUser}
          user={selectedUser}
          isDarkMode={isDarkMode}
        />
      )}

      {/* Delete Confirmation Modal */}
      {showDeleteConfirm && selectedUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div 
            className="absolute inset-0 bg-black/50 backdrop-blur-sm"
            onClick={() => setShowDeleteConfirm(false)}
          />
          <div className={`relative w-full max-w-md rounded-lg shadow-xl ${
            isDarkMode ? 'bg-gray-800 border border-gray-700' : 'bg-white'
          }`}>
            <div className="p-6">
              <div className="flex items-center gap-3 mb-4">
                <div className="p-2 bg-red-100 text-red-600 rounded-full">
                  <span className="material-symbols-outlined">warning</span>
                </div>
                <h3 className={`text-lg font-semibold ${isDarkMode ? 'text-white' : 'text-[#111827]'}`}>
                  Revoke Access
                </h3>
              </div>
              <p className={`mb-4 ${isDarkMode ? 'text-gray-300' : 'text-gray-600'}`}>
                Are you sure you want to revoke access for <strong>{selectedUser.name}</strong>? 
                This will deactivate their account and they will no longer be able to make announcements.
              </p>
              <div className={`p-3 rounded mb-6 text-sm ${
                isDarkMode ? 'bg-gray-700 text-gray-300' : 'bg-gray-50 text-gray-600'
              }`}>
                <p>User ID: #{selectedUser.id}</p>
                <p>Current Status: {selectedUser.is_active ? 'Active' : 'Inactive'}</p>
              </div>
              <div className="flex justify-end gap-3">
                <button
                  onClick={() => setShowDeleteConfirm(false)}
                  className={`px-4 py-2 text-sm font-medium rounded transition-colors ${
                    isDarkMode 
                      ? 'text-gray-300 hover:text-white hover:bg-gray-700' 
                      : 'text-gray-700 hover:text-gray-900 hover:bg-gray-100'
                  }`}
                >
                  Cancel
                </button>
                <button
                  onClick={handleConfirmDelete}
                  className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white text-sm font-medium rounded transition-colors"
                >
                  Revoke Access
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
