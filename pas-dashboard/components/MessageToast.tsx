'use client';

import React from 'react';

interface MessageToastProps {
  message: string;
  type: 'success' | 'error' | 'info';
  isDarkMode?: boolean;
}

const styles = {
  success: 'bg-green-100 text-green-800 border-green-200',
  error: 'bg-red-100 text-red-800 border-red-200',
  info: 'bg-blue-100 text-blue-800 border-blue-200',
};

const darkStyles = {
  success: 'bg-green-900/50 text-green-200 border-green-700',
  error: 'bg-red-900/50 text-red-200 border-red-700',
  info: 'bg-blue-900/50 text-blue-200 border-blue-700',
};

export default function MessageToast({ message, type, isDarkMode = false }: MessageToastProps) {
  return (
    <div className="fixed bottom-6 right-6 z-50">
      <div className={`px-6 py-3 rounded-lg border shadow-lg font-medium ${
        isDarkMode ? darkStyles[type] : styles[type]
      }`}>
        {message}
      </div>
    </div>
  );
}
