import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { authFetch } from '../api/authFetch';
import { useAuth } from '../auth/AuthProvider';
import { useTheme } from '../theme/ThemeProvider';

const AccountContext = createContext(null);

/**
 * The signed-in user's account row, loaded once for the header, /account and
 * /settings. GET /me creates or refreshes the row; its night mode setting is
 * applied when it arrives.
 *
 *   account         the GET /me body, or null until it loads
 *   error           why it couldn't load, or ''
 *   saveSettings()  PATCH /me/settings; throws ApiError if it fails
 */
export function AccountProvider({ children }) {
  const { sessionExpired } = useAuth();
  const { setNightMode } = useTheme();
  const [account, setAccount] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    authFetch('/me')
      .then((body) => {
        if (cancelled) return;
        setAccount(body);
        setNightMode(body.settings.night_mode);
      })
      .catch((err) => {
        if (cancelled) return;
        if (err.status === 401) sessionExpired();
        else setError(`Couldn't load your account (${err.message}).`);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionExpired, setNightMode]);

  const saveSettings = useCallback(
    async (changes) => {
      try {
        const settings = await authFetch('/me/settings', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(changes),
        });
        setAccount((current) => ({ ...current, settings }));
      } catch (err) {
        if (err.status === 401) sessionExpired();
        throw err;
      }
    },
    [sessionExpired],
  );

  const value = useMemo(() => ({ account, error, saveSettings }), [account, error, saveSettings]);
  return <AccountContext.Provider value={value}>{children}</AccountContext.Provider>;
}

export function useAccount() {
  return useContext(AccountContext);
}
