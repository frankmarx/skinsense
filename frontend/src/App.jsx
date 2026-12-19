import React, { useState, useEffect, Suspense, lazy } from 'react';
import { Header } from './components/Header';
import { InventoryPage } from './inventory/InventoryPage';
import { AuthGate } from './auth/AuthGate';

// The admin panel (run controls, run log, pipeline health) lives in its own
// chunk, loaded only when an admin opens it.
const AdminConsole = lazy(() =>
  import('./admin/AdminConsole').then((module) => ({ default: module.AdminConsole })),
);

// Keeps a failed admin chunk load (e.g. offline) from taking down the dashboard.
class AdminErrorBoundary extends React.Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return <p role="alert" className="page error-text">Couldn't load the admin panel: {this.state.error.message}</p>;
    }
    return this.props.children;
  }
}

/**
 * Nothing renders until someone signs in: AuthGate shows the Cognito login
 * first. The admin panel (sliders icon in the header) is offered only to members of the `admin` group
 * (the backend enforces the group on admin routes either way).
 */
export default function App() {
  const [theme, setTheme] = useState(localStorage.getItem('theme') || 'dark');

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  const toggleTheme = () => setTheme((t) => (t === 'light' ? 'dark' : 'light'));

  return (
    <AuthGate>
      {(auth) => <SignedInApp {...auth} theme={theme} toggleTheme={toggleTheme} />}
    </AuthGate>
  );
}

function SignedInApp({ email, isAdmin, signOut, sessionExpired, theme, toggleTheme }) {
  const [showAdmin, setShowAdmin] = useState(false);

  return (
    <div className="app-container">
      <Header
        theme={theme}
        toggleTheme={toggleTheme}
        showAdmin={showAdmin}
        setShowAdmin={setShowAdmin}
        showAdminToggle={isAdmin}
        userLabel={email}
        signOut={signOut}
      />
      {isAdmin && showAdmin ? (
        <AdminErrorBoundary>
          <Suspense fallback={<p className="page muted">Loading admin panel…</p>}>
            <AdminConsole signOut={signOut} sessionExpired={sessionExpired} userLabel={email} />
          </Suspense>
        </AdminErrorBoundary>
      ) : (
        <InventoryPage sessionExpired={sessionExpired} />
      )}
    </div>
  );
}
