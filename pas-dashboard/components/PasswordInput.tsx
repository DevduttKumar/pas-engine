'use client';

import React, { useState } from 'react';

/**
 * A password field with a show/hide toggle.
 *
 * Used for every password/secret in the dashboard — login, setup wizard, profile,
 * SMTP app password, IP-config secret — so the behaviour and the icon stay identical
 * everywhere instead of drifting per-form.
 *
 * Pass the same `className` you would give a plain <input>; the right padding needed to
 * clear the eye button is added here. (Tailwind resolves `pr-10` over an inherited `px-3`,
 * because side utilities are emitted after axis utilities.)
 */
interface PasswordInputProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type'> {
  isDarkMode?: boolean;
}

export default function PasswordInput({
  className = '',
  isDarkMode = false,
  ...inputProps
}: PasswordInputProps) {
  const [visible, setVisible] = useState(false);

  return (
    <div className="relative">
      <input
        {...inputProps}
        type={visible ? 'text' : 'password'}
        className={`${className} pr-10`}
      />
      <button
        type="button"
        onClick={() => setVisible((v) => !v)}
        // Deliberately focusable (no tabIndex={-1}): a keyboard-only admin has to be able
        // to reveal what they typed, same as anyone else.
        aria-label={visible ? 'Hide password' : 'Show password'}
        aria-pressed={visible}
        title={visible ? 'Hide password' : 'Show password'}
        className={`absolute inset-y-0 right-0 flex items-center px-3 rounded-r transition-colors
          focus:outline-none focus:ring-2 focus:ring-[#0F52BA]/30 ${
            isDarkMode
              ? 'text-gray-400 hover:text-white'
              : 'text-[#6B7280] hover:text-[#0F52BA]'
          }`}
      >
        <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
          {visible ? 'visibility_off' : 'visibility'}
        </span>
      </button>
    </div>
  );
}
