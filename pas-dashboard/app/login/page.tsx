'use client';

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { getApiUrl } from '@/lib/api';
import PasswordInput from '@/components/PasswordInput';

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsLoading(true);
    setError('');

    try {
      const res = await fetch(getApiUrl('/api/auth/login'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: email, password }),
      });

      const data = await res.json();

      if (res.ok && data.access_token) {
        // Store token
        localStorage.setItem('pas_token', data.access_token);
        localStorage.setItem('pas_user', JSON.stringify({
          username: data.sub || email,
          role: data.role,
          client_id: data.client_id,
        }));
        // Redirect to dashboard
        router.push('/');
      } else {
        setError(data.detail || 'Invalid credentials');
      }
    } catch (err) {
      setError('Connection failed. Please try again.');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col md:flex-row overflow-hidden bg-[#F8F9FA]">
      {/* Left Pane: Login Form */}
      <div className="w-full md:w-[40%] bg-white flex flex-col relative h-screen">
        {/* Brand Header */}
        <div className="absolute top-0 left-0 w-full p-8">
          <div className="inline-flex items-center gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/pas-logo.svg" alt="PAS Engine" className="h-11 w-11 shrink-0" />
            <div>
              <p
                className="text-[#111827] text-base font-bold tracking-tight leading-tight"
                style={{ fontFamily: 'Space Grotesk, sans-serif' }}
              >
                PAS Engine
              </p>
              <p
                className="text-[#6B7280] text-[11px] font-medium tracking-wider uppercase"
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                Telephone Interface Module
              </p>
            </div>
          </div>
        </div>

        {/* Form Container */}
        <div className="flex-1 flex flex-col justify-center items-center px-6">
          <div className="w-full max-w-[320px] flex flex-col gap-8">
            {/* Headers */}
            <div className="space-y-2">
              <h1 className="text-[#111827] text-2xl font-semibold tracking-tight" style={{ fontFamily: 'Space Grotesk, sans-serif' }}>
                Admin Access
              </h1>
              <p className="text-[#6B7280] text-sm" style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}>
                Secure entry for system administrators.
              </p>
            </div>

            {/* Auth Form */}
            <form className="flex flex-col gap-5" onSubmit={handleSubmit}>
              {/* Username Input */}
              <div className="flex flex-col gap-1.5">
                <label 
                  className="text-[#6B7280] text-xs font-medium uppercase tracking-wide" 
                  htmlFor="email"
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                >
                  Username
                </label>
                <div className="relative">
                  <input
                    className="w-full h-10 px-3 bg-white border border-[#E5E7EB] rounded text-[#111827] text-sm placeholder:text-gray-400 transition-all focus:outline-none focus:ring-2 focus:ring-[rgba(15,82,186,0.2)] focus:border-[#0F52BA]"
                    id="email"
                    name="email"
                    placeholder="admin"
                    type="text"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                  />
                </div>
              </div>

              {/* Password Input */}
              <div className="flex flex-col gap-1.5">
                <div className="flex justify-between items-center">
                  <label 
                    className="text-[#6B7280] text-xs font-medium uppercase tracking-wide" 
                    htmlFor="password"
                    style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                  >
                    Password
                  </label>
                </div>
                <PasswordInput
                  className="w-full h-10 pl-3 bg-white border border-[#E5E7EB] rounded text-[#111827] text-sm placeholder:text-gray-400 transition-all focus:outline-none focus:ring-2 focus:ring-[rgba(15,82,186,0.2)] focus:border-[#0F52BA]"
                  id="password"
                  name="password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                />
              </div>

              {/* Submit Button */}
              <button
                className="h-10 w-full bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-[13px] font-medium uppercase tracking-[0.05em] rounded transition-colors flex items-center justify-center gap-2 shadow-sm disabled:opacity-50 disabled:cursor-not-allowed"
                type="submit"
                disabled={isLoading}
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                {isLoading ? (
                  <>
                    <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Authenticating...
                  </>
                ) : (
                  <>
                    <span className="material-symbols-outlined text-[18px]">lock</span>
                    Authenticate
                  </>
                )}
              </button>

              {/* Forgot Password / Links */}
              <div className="flex justify-between items-center mt-2">
                <a 
                  className="text-xs text-[#6B7280] hover:text-[#0F52BA] transition-colors" 
                  href="#"
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                >
                  Forgot password?
                </a>
                <a 
                  className="text-xs text-[#6B7280] hover:text-[#0F52BA] transition-colors flex items-center gap-1" 
                  href="#"
                  style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
                >
                  <span className="material-symbols-outlined text-[14px]">help</span>
                  Support
                </a>
              </div>
            </form>

            {/* Error State */}
            {error && (
              <div className="bg-red-50 border border-red-100 p-3 rounded flex gap-3 items-start">
                <span className="material-symbols-outlined text-[#DC2626] text-[20px] mt-0.5">warning</span>
                <div>
                  <p className="text-[#DC2626] text-sm font-medium">Authentication failed</p>
                  <p className="text-red-600 text-xs mt-0.5">{error}</p>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Footer Info */}
        <div className="absolute bottom-0 left-0 w-full p-6 text-center md:text-left">
          <p className="text-[11px] text-gray-400 font-mono" style={{ fontFamily: 'JetBrains Mono, monospace' }}>
            v3.0.0 • SYSTEM SECURE
          </p>
        </div>
      </div>

      {/* Right Pane: Brand/Visual */}
      <div className="hidden md:flex md:w-[60%] bg-[#0F52BA] relative overflow-hidden flex-col justify-between p-12">
        {/* Geometric Watermark Pattern */}
        <div 
          className="absolute inset-0 opacity-30 bg-[length:40px_40px]"
          style={{
            backgroundImage: 'linear-gradient(to right, rgba(255, 255, 255, 0.05) 1px, transparent 1px), linear-gradient(to bottom, rgba(255, 255, 255, 0.05) 1px, transparent 1px)'
          }}
        />
        
        {/* Large Gradient Overlay for depth */}
        <div className="absolute inset-0 bg-gradient-to-tr from-[#0F52BA] via-transparent to-[#0A3d8F] opacity-90" />
        
        {/* Decorative Abstract Element */}
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[600px] h-[600px] border border-white/10 rounded-full" />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[450px] h-[450px] border border-white/10 rounded-full" />
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[300px] h-[300px] border border-white/20 rounded-full flex items-center justify-center">
          <div className="w-2 h-2 bg-white rounded-full animate-pulse shadow-[0_0_20px_rgba(255,255,255,0.5)]" />
        </div>

        {/* Module title — top-left, aligned with the heading below */}
        <h1
          className="absolute top-12 left-12 right-12 z-10 text-white text-4xl font-semibold tracking-tight"
          style={{ fontFamily: 'Space Grotesk, sans-serif' }}
        >
          Telephone Interface Module
        </h1>

        {/* Content on Right Pane */}
        <div className="relative z-10 h-full flex flex-col justify-end">
          <div className="max-w-md">
            <div className="w-12 h-1 bg-white/30 mb-6" />
            <h2 
              className="text-white text-4xl font-bold leading-tight mb-4"
              style={{ fontFamily: 'Space Grotesk, sans-serif' }}
            >
              Centralized Public Announcement Administration.
            </h2>
            <p 
              className="text-blue-100 text-lg font-light leading-relaxed"
              style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
            >
              Rapidly manage passkeys, zones, and announcement logs across your entire facility network.
            </p>
          </div>
          
          <div className="mt-12 flex gap-8">
            <div className="flex flex-col gap-1">
              <span 
                className="text-white/60 text-xs uppercase tracking-wider font-bold"
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                System Status
              </span>
              <div className="flex items-center gap-2">
                <span className="block w-2 h-2 rounded-full bg-emerald-400 shadow-[0_0_10px_rgba(52,211,153,0.5)]" />
                <span 
                  className="text-white font-mono text-sm"
                  style={{ fontFamily: 'JetBrains Mono, monospace' }}
                >
                  ONLINE
                </span>
              </div>
            </div>
            <div className="flex flex-col gap-1">
              <span 
                className="text-white/60 text-xs uppercase tracking-wider font-bold"
                style={{ fontFamily: 'IBM Plex Sans, sans-serif' }}
              >
                API Version
              </span>
              <span 
                className="text-white font-mono text-sm"
                style={{ fontFamily: 'JetBrains Mono, monospace' }}
              >
                v3.0
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Load Google Fonts */}
      <link rel="preconnect" href="https://fonts.googleapis.com" />
      <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      <link 
        href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&family=JetBrains+Mono:wght@400;500&family=Space+Grotesk:wght@300;400;500;600;700&display=swap" 
        rel="stylesheet" 
      />
      <link 
        href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:wght,FILL@100..700,0..1&display=swap" 
        rel="stylesheet" 
      />
    </div>
  );
}
