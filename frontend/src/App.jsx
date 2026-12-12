import React, { useState, useEffect, Suspense, lazy } from 'react';
import { Header } from './components/Header';
import { PriceGrid as DashboardPage } from './pages/DashboardPage';
import { authFetch } from './api/authFetch';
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

const PAGE_SIZE = 500; // backend caps limit at 500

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
  const [prices, setPrices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState('name-asc');

  // Fetches every item by walking the paginated /skin-data/items endpoint.
  const fetchPrices = async () => {
    setLoading(true);
    try {
      const items = [];
      let offset = 0;
      let total = Infinity;
      while (offset < total) {
        const data = await authFetch(`/skin-data/items?limit=${PAGE_SIZE}&offset=${offset}`);
        total = data.total ?? 0;
        const page = data.items ?? [];
        if (page.length === 0) break;
        items.push(...page);
        offset += page.length;
      }
      setPrices(items);
      setError(null);
    } catch (err) {
      if (err.status === 401) sessionExpired();
      else setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPrices();
    // Once per sign-in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
        <DashboardPage
          prices={prices}
          loading={loading}
          error={error}
          fetchPrices={fetchPrices}
          searchQuery={searchQuery}
          setSearchQuery={setSearchQuery}
          sortBy={sortBy}
          setSortBy={setSortBy}
        />
      )}
    </div>
  );
}
