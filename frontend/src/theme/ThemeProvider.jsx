import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';

const STORAGE_KEY = 'theme';
const ThemeContext = createContext(null);

/**
 * Night mode for the whole app: { nightMode, setNightMode }. Applies the look
 * and remembers it in this browser, for the signed-out pages and the moment
 * before the account loads. The saved choice lives on the account
 * (AccountProvider).
 */
export function ThemeProvider({ children }) {
  const [nightMode, setNightMode] = useState(() => localStorage.getItem(STORAGE_KEY) !== 'light');

  useEffect(() => {
    const theme = nightMode ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem(STORAGE_KEY, theme);
  }, [nightMode]);

  const value = useMemo(() => ({ nightMode, setNightMode }), [nightMode]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme() {
  return useContext(ThemeContext);
}
