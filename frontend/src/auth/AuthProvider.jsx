import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { getCurrentUser, signOut as clearSession } from './cognito';

const AuthContext = createContext(null);

/**
 * Who is signed in, for the whole app. Reads the Cognito session from
 * localStorage on load (refreshing the ID token if needed), and exposes:
 *
 *   user            { name, email, emailVerified, isAdmin } or null
 *   ready           false until the first check finishes
 *   refresh()       re-read the session (after sign-in)
 *   signOut()       clear the session and go to /sign-in
 *   sessionExpired(message)  same, with a notice above the sign-in form
 *                   (called on an API 401)
 */
export function AuthProvider({ children }) {
  const navigate = useNavigate();
  const [state, setState] = useState({ ready: false, user: null });

  const refresh = useCallback(async () => {
    const user = await getCurrentUser().catch(() => null);
    setState({ ready: true, user });
    return user;
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const signOut = useCallback(
    (notice) => {
      clearSession();
      setState({ ready: true, user: null });
      navigate('/sign-in', { replace: true, state: notice ? { notice } : undefined });
    },
    [navigate],
  );

  const sessionExpired = useCallback(
    (message = 'Your session has expired. Please sign in again.') => signOut(message),
    [signOut],
  );

  const value = useMemo(
    () => ({ ...state, refresh, signOut: () => signOut(), sessionExpired }),
    [state, refresh, signOut, sessionExpired],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  return useContext(AuthContext);
}

/** Only same-site paths, so ?next= can't send anyone off the site. */
export const safeNext = (value, fallback = '/') =>
  value?.startsWith('/') && !value.startsWith('//') ? value : fallback;

/**
 * Wraps signed-in pages: signed-out visitors go to /sign-in?next=<this page>,
 * so signing in lands back here.
 */
export function RequireAuth({ children }) {
  const { ready, user } = useAuth();
  const { pathname, search } = useLocation();
  if (!ready) return <p className="page muted">Loading…</p>;
  if (!user) return <Navigate to={`/sign-in?next=${encodeURIComponent(pathname + search)}`} replace />;
  return children;
}

/** Wraps /sign-in, /sign-up and /forgot-password: signed-in users go to `to`. */
export function SignedOutOnly({ to = '/account', children }) {
  const { ready, user } = useAuth();
  if (!ready) return null;
  if (user) return <Navigate to={to} replace />;
  return children;
}
