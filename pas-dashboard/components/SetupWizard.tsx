'use client';

import React, { useEffect, useState } from 'react';
import PasswordInput from '@/components/PasswordInput';
import {
  fetchSetupStatus,
  completeSetup,
  SetupStatus,
  SetupCompletePayload,
} from '@/lib/api';

interface SetupWizardProps {
  user: { username: string; role: string; client_id: number };
  isDarkMode?: boolean;
  onComplete: () => void;
  onLogout: () => void;
}

type Step = 0 | 1 | 2 | 3 | 4;

const STEPS = [
  { id: 0 as Step, label: 'Password', icon: 'lock' },
  { id: 1 as Step, label: 'IVR number', icon: 'dialpad' },
  { id: 2 as Step, label: 'Amplifier', icon: 'speaker' },
  { id: 3 as Step, label: 'Officer PIN', icon: 'pin' },
  { id: 4 as Step, label: 'Review', icon: 'check_circle' },
];

export default function SetupWizard({
  user,
  isDarkMode = false,
  onComplete,
  onLogout,
}: SetupWizardProps) {
  const [step, setStep] = useState<Step>(0);
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultChecklist, setResultChecklist] = useState<{
    registrar_host: string;
    registrar_port: number;
    sip_extension: string;
    note: string;
  } | null>(null);

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [skipPassword, setSkipPassword] = useState(false);

  const [ivrNumber, setIvrNumber] = useState('9090');
  const [zoneNumber, setZoneNumber] = useState('');
  const [ampUser, setAmpUser] = useState('PSB01');
  const [zoneName, setZoneName] = useState('Main Zone');
  const [sipExtension, setSipExtension] = useState('1004');
  const [ampIp, setAmpIp] = useState('');

  const [officerName, setOfficerName] = useState('Duty Officer');
  const [officerPin, setOfficerPin] = useState('');
  const [skipPin, setSkipPin] = useState(false);

  const [ntpServer, setNtpServer] = useState('pool.ntp.org');
  const [skipNtp, setSkipNtp] = useState(true);

  const inputCls = `w-full h-11 px-3 rounded-lg border focus:ring-2 focus:ring-[#0F52BA]/25 focus:border-[#0F52BA] outline-none transition-all ${
    isDarkMode ? 'bg-gray-900 border-gray-600 text-white' : 'bg-white border-slate-200 text-slate-900'
  }`;
  const labelCls = `text-sm font-semibold ${isDarkMode ? 'text-gray-200' : 'text-slate-700'}`;
  const hintCls = `text-xs ${isDarkMode ? 'text-gray-500' : 'text-slate-400'}`;
  const cardCls = `rounded-2xl border shadow-lg ${isDarkMode ? 'bg-gray-800 border-gray-700' : 'bg-white border-slate-200'}`;

  useEffect(() => {
    (async () => {
      setLoadingStatus(true);
      try {
        const s = await fetchSetupStatus();
        if (s) {
          setStatus(s);
          if (s.ivr_dialin_number) setIvrNumber(s.ivr_dialin_number);
          if (s.amp_ip) setAmpIp(s.amp_ip);
          if (s.ntp_server) {
            setNtpServer(s.ntp_server);
            setSkipNtp(false);
          }
        }
      } finally {
        setLoadingStatus(false);
      }
    })();
  }, []);

  const validateStep = (): string | null => {
    if (step === 0 && !skipPassword) {
      if (!currentPassword) return 'Enter the current admin password';
      if (newPassword.length < 6) return 'New password must be at least 6 characters';
      if (newPassword !== confirmPassword) return 'New passwords do not match';
    }
    if (step === 1) {
      if (!/^\d{2,7}$/.test(ivrNumber.trim())) return 'IVR number must be 2–7 digits';
    }
    if (step === 2) {
      if (!zoneName.trim()) return 'Zone name is required';
      if (!/^\d{1,10}$/.test(zoneNumber.trim())) {
        return 'Zone number must be numeric and match the amplifier\u2019s zone number (ZONE04 \u2192 4)';
      }
      if (!sipExtension.trim()) return 'Amplifier SIP extension is required';
      if (!/^(?:\d{1,3}\.){3}\d{1,3}$/.test(ampIp.trim())) {
        return 'Amplifier IP is required and must be a valid IPv4 address';
      }
      if (!/^[A-Za-z0-9_-]{1,32}$/.test(ampUser.trim())) {
        return 'User name may only contain letters, digits, - and _';
      }
    }
    if (step === 3 && !skipPin) {
      // Exactly 4 — the IVR always collects 4 digits, so a longer PIN can never be entered.
      if (!/^\d{4}$/.test(officerPin.trim())) return 'Officer PIN must be exactly 4 digits';
      if (!officerName.trim()) return 'Officer name is required when setting a PIN';
    }
    return null;
  };

  const goNext = () => {
    const err = validateStep();
    if (err) {
      setError(err);
      return;
    }
    setError(null);
    setStep((s) => Math.min(4, s + 1) as Step);
  };

  const goBack = () => {
    setError(null);
    setStep((s) => Math.max(0, s - 1) as Step);
  };

  const handleFinish = async () => {
    const err = validateStep();
    if (err) {
      setError(err);
      return;
    }
    // re-validate all required fields
    if (!/^\d{2,7}$/.test(ivrNumber.trim()) || !zoneName.trim() || !sipExtension.trim()) {
      setError('Please complete IVR number and amplifier zone details');
      return;
    }
    if (!skipPassword) {
      if (!currentPassword || newPassword.length < 6 || newPassword !== confirmPassword) {
        setError('Fix the password step before finishing');
        setStep(0);
        return;
      }
    }

    setSubmitting(true);
    setError(null);
    const payload: SetupCompletePayload = {
      ivr_number: ivrNumber.trim(),
      zone_number: zoneNumber.trim(),
      zone_name: zoneName.trim(),
      sip_extension: sipExtension.trim(),
    };
    if (ampIp.trim()) payload.amp_ip = ampIp.trim();
    payload.amp_user = ampUser.trim() || 'PSB01';
    if (!skipPassword) {
      payload.current_password = currentPassword;
      payload.new_password = newPassword;
    }
    if (!skipPin && officerPin.trim()) {
      payload.officer_name = officerName.trim();
      payload.officer_pin = officerPin.trim();
    }
    if (!skipNtp && ntpServer.trim()) {
      payload.ntp_server = ntpServer.trim();
    }

    try {
      const res = await completeSetup(payload);
      if (res.status !== 'success') {
        setError(res.detail || res.message || 'Setup failed');
        return;
      }
      if (res.data?.amp_checklist) {
        setResultChecklist(res.data.amp_checklist);
      } else {
        onComplete();
      }
    } catch {
      setError('Could not complete setup — check that the API is reachable');
    } finally {
      setSubmitting(false);
    }
  };

  if (loadingStatus) {
    return (
      <div className={`min-h-screen flex items-center justify-center ${isDarkMode ? 'bg-gray-900' : 'bg-slate-50'}`}>
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-4 border-[#0F52BA] border-t-transparent rounded-full animate-spin" />
          <p className={hintCls}>Loading setup…</p>
        </div>
      </div>
    );
  }

  // Post-success amp checklist screen
  if (resultChecklist) {
    const host = resultChecklist.registrar_host;
    return (
      <div className={`min-h-screen flex items-center justify-center p-6 ${isDarkMode ? 'bg-gray-900' : 'bg-slate-50'}`}>
        <div className={`${cardCls} w-full max-w-lg p-8 space-y-6`}>
          <div className="flex items-center gap-3">
            <span className="material-symbols-outlined text-4xl text-green-500">task_alt</span>
            <div>
              <h1 className={`text-2xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Site setup complete</h1>
              <p className={hintCls}>One more step on the amplifier hardware</p>
            </div>
          </div>
          <div className={`rounded-xl p-4 space-y-2 text-sm ${isDarkMode ? 'bg-gray-900/60 text-gray-200' : 'bg-slate-50 text-slate-700'}`}>
            <p className="font-semibold">Configure the PA amplifier SIP client:</p>
            <ul className="list-disc pl-5 space-y-1">
              <li>
                Registrar / server: <code className="font-mono font-semibold">{host}:{resultChecklist.registrar_port}</code>
              </li>
              <li>
                SIP extension: <code className="font-mono font-semibold">{resultChecklist.sip_extension}</code>
              </li>
              <li>Use the FreeSWITCH directory password for that extension (default lab: <code className="font-mono">1234</code>)</li>
            </ul>
            <p className={hintCls}>{resultChecklist.note}</p>
          </div>
          <button
            type="button"
            onClick={onComplete}
            className="w-full h-11 rounded-lg bg-[#0F52BA] hover:bg-[#0A3d8F] text-white font-semibold"
          >
            Open dashboard
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className={`min-h-screen flex flex-col ${isDarkMode ? 'bg-gray-900' : 'bg-slate-50'}`}>
      <header className={`px-6 py-4 border-b flex items-center justify-between ${isDarkMode ? 'border-gray-800 bg-gray-900/80' : 'border-slate-200 bg-white/80'}`}>
        <div className="flex items-center gap-3">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/pas-logo.svg" alt="PAS Engine" className="h-9 w-9 shrink-0" />
          <div>
            <p className="text-xs font-semibold tracking-wide text-[#0F52BA] uppercase">PAS Engine • TIM</p>
            <h1 className={`text-lg font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Initial site setup</h1>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className={`text-sm ${isDarkMode ? 'text-gray-400' : 'text-slate-500'}`}>{user.username}</span>
          <button type="button" onClick={onLogout} className={`text-sm font-medium ${isDarkMode ? 'text-red-400' : 'text-red-600'}`}>
            Sign out
          </button>
        </div>
      </header>

      <main className="flex-1 flex items-start justify-center p-6">
        <div className={`${cardCls} w-full max-w-2xl overflow-hidden`}>
          {/* Step indicator */}
          <div className={`px-6 py-4 border-b flex flex-wrap gap-2 ${isDarkMode ? 'border-gray-700' : 'border-slate-100'}`}>
            {STEPS.map((s) => {
              const active = step === s.id;
              const done = step > s.id;
              return (
                <div
                  key={s.id}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold ${
                    active
                      ? 'bg-[#0F52BA] text-white'
                      : done
                      ? isDarkMode
                        ? 'bg-green-900/40 text-green-300'
                        : 'bg-green-50 text-green-700'
                      : isDarkMode
                      ? 'bg-gray-700 text-gray-400'
                      : 'bg-slate-100 text-slate-500'
                  }`}
                >
                  <span className="material-symbols-outlined text-[14px]">{done && !active ? 'check' : s.icon}</span>
                  {s.label}
                </div>
              );
            })}
          </div>

          <div className="p-6 sm:p-8 space-y-5">
            {error && (
              <div className={`border px-4 py-3 rounded-lg text-sm ${isDarkMode ? 'border-red-700 bg-red-900/30 text-red-200' : 'border-red-200 bg-red-50 text-red-800'}`}>
                {error}
              </div>
            )}

            {step === 0 && (
              <div className="space-y-4">
                <div>
                  <h2 className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Secure the admin account</h2>
                  <p className={hintCls}>Change the factory default password before going live.</p>
                </div>
                <label className="flex items-center gap-2 text-sm cursor-pointer">
                  <input type="checkbox" checked={skipPassword} onChange={(e) => setSkipPassword(e.target.checked)} />
                  <span className={isDarkMode ? 'text-gray-300' : 'text-slate-600'}>Skip for now (not recommended)</span>
                </label>
                {!skipPassword && (
                  <div className="space-y-3">
                    <div className="space-y-1.5">
                      <label className={labelCls}>Current password</label>
                      <PasswordInput className={inputCls} isDarkMode={isDarkMode} value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} placeholder="super_secret_password" autoComplete="current-password" />
                    </div>
                    <div className="space-y-1.5">
                      <label className={labelCls}>New password</label>
                      <PasswordInput className={inputCls} isDarkMode={isDarkMode} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} autoComplete="new-password" />
                    </div>
                    <div className="space-y-1.5">
                      <label className={labelCls}>Confirm new password</label>
                      <PasswordInput className={inputCls} isDarkMode={isDarkMode} value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} autoComplete="new-password" />
                    </div>
                  </div>
                )}
              </div>
            )}

            {step === 1 && (
              <div className="space-y-4">
                <div>
                  <h2 className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>IVR dial-in number</h2>
                  <p className={hintCls}>The number officers dial on their SIP phone to reach the announcement IVR.</p>
                </div>
                <div className="space-y-1.5">
                  <label className={labelCls}>Dial-in number</label>
                  <input
                    type="text"
                    inputMode="numeric"
                    className={inputCls}
                    value={ivrNumber}
                    onChange={(e) => setIvrNumber(e.target.value.replace(/[^\d]/g, ''))}
                    placeholder="9090"
                  />
                </div>
              </div>
            )}

            {step === 2 && (
              <div className="space-y-4">
                <div>
                  <h2 className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Zone &amp; amplifier</h2>
                  <p className={hintCls}>
                    Announcements are streamed straight to the amplifier. The zone number must match the amplifier&apos;s own zone number &mdash; read NAME from its config.xml (ZONE04 &rarr; enter 4). User name is the source slot on the amp, usually PSB01.
                  </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1.5">
                    <label className={labelCls}>Zone number</label>
                    <input type="text" inputMode="numeric" className={inputCls} value={zoneNumber}
                      onChange={(e) => setZoneNumber(e.target.value.replace(/\D/g, ''))} placeholder="e.g. 4" />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Zone name</label>
                    <input type="text" className={inputCls} value={zoneName} onChange={(e) => setZoneName(e.target.value)} placeholder="Main Zone" />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Amp SIP extension</label>
                    <input type="text" className={inputCls} value={sipExtension} onChange={(e) => setSipExtension(e.target.value)} placeholder="1004" />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>Amplifier IP</label>
                    <input type="text" className={inputCls} value={ampIp} onChange={(e) => setAmpIp(e.target.value)} placeholder="192.168.x.x" />
                  </div>
                  <div className="space-y-1.5">
                    <label className={labelCls}>User name</label>
                    <input type="text" className={inputCls} value={ampUser} onChange={(e) => setAmpUser(e.target.value)} placeholder="PSB01" />
                  </div>
                </div>
                <p className={hintCls}>
                  Amplifier will be addressed as{' '}
                  <span className="font-mono font-semibold">
                    [{ampUser || 'PSB01'}] / [{zoneNumber ? `ZONE${String(parseInt(zoneNumber, 10)).padStart(2, '0')}` : '\u2014'}]
                  </span>
                </p>
              </div>
            )}

            {step === 3 && (
              <div className="space-y-4">
                <div>
                  <h2 className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Officer PIN (optional)</h2>
                  <p className={hintCls}>PIN entered on the IVR after the welcome prompt. You can add more later under Users.</p>
                </div>
                <label className="flex items-center gap-2 text-sm cursor-pointer">
                  <input type="checkbox" checked={skipPin} onChange={(e) => setSkipPin(e.target.checked)} />
                  <span className={isDarkMode ? 'text-gray-300' : 'text-slate-600'}>Skip — I&apos;ll add PINs later</span>
                </label>
                {!skipPin && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="space-y-1.5">
                      <label className={labelCls}>Officer name</label>
                      <input type="text" className={inputCls} value={officerName} onChange={(e) => setOfficerName(e.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <label className={labelCls}>PIN (4 digits)</label>
                      <input type="text" inputMode="numeric" maxLength={4} className={inputCls} value={officerPin} onChange={(e) => setOfficerPin(e.target.value.replace(/[^\d]/g, '').slice(0, 4))} />
                    </div>
                  </div>
                )}
                <div className={`pt-2 border-t ${isDarkMode ? 'border-gray-700' : 'border-slate-100'}`}>
                  <label className="flex items-center gap-2 text-sm cursor-pointer mb-3">
                    <input type="checkbox" checked={!skipNtp} onChange={(e) => setSkipNtp(!e.target.checked)} />
                    <span className={isDarkMode ? 'text-gray-300' : 'text-slate-600'}>Also set NTP time source</span>
                  </label>
                  {!skipNtp && (
                    <div className="space-y-1.5">
                      <label className={labelCls}>NTP server</label>
                      <input type="text" className={inputCls} value={ntpServer} onChange={(e) => setNtpServer(e.target.value)} placeholder="pool.ntp.org" />
                    </div>
                  )}
                </div>
              </div>
            )}

            {step === 4 && (
              <div className="space-y-4">
                <div>
                  <h2 className={`text-xl font-bold ${isDarkMode ? 'text-white' : 'text-slate-900'}`}>Review &amp; finish</h2>
                  <p className={hintCls}>Confirm site details, then apply. FreeSWITCH will reload the dialplan live.</p>
                </div>
                <dl className={`rounded-xl p-4 space-y-2 text-sm ${isDarkMode ? 'bg-gray-900/50 text-gray-200' : 'bg-slate-50 text-slate-700'}`}>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>Admin password</dt><dd>{skipPassword ? 'Unchanged' : 'Will be updated'}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>IVR dial-in</dt><dd className="font-mono font-semibold">{ivrNumber}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>Zone</dt><dd>{zoneNumber} — {zoneName}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>Amp SIP ext</dt><dd className="font-mono font-semibold">{sipExtension}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>Amp IP</dt><dd>{ampIp || '—'}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>Officer PIN</dt><dd>{skipPin || !officerPin ? 'Skipped' : `${officerName} / ${officerPin}`}</dd></div>
                  <div className="flex justify-between gap-4"><dt className={hintCls}>NTP</dt><dd>{skipNtp ? 'Skipped' : ntpServer}</dd></div>
                </dl>
              </div>
            )}

            <div className="flex items-center justify-between pt-2 gap-3">
              <button
                type="button"
                onClick={goBack}
                disabled={step === 0 || submitting}
                className={`px-4 h-10 rounded-lg text-sm font-medium disabled:opacity-40 ${
                  isDarkMode ? 'text-gray-300 hover:bg-gray-700' : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                Back
              </button>
              {step < 4 ? (
                <button type="button" onClick={goNext} className="px-6 h-10 rounded-lg bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-sm font-semibold">
                  Continue
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleFinish}
                  disabled={submitting}
                  className="px-6 h-10 rounded-lg bg-[#0F52BA] hover:bg-[#0A3d8F] text-white text-sm font-semibold disabled:opacity-50 flex items-center gap-2"
                >
                  {submitting ? (
                    <>
                      <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                      Applying…
                    </>
                  ) : (
                    'Finish setup'
                  )}
                </button>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
