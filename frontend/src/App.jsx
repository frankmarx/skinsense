import React, { useState, useEffect, Suspense, lazy } from 'react';
import { Header } from './components/Header';
import { PriceGrid as DashboardPage } from './pages/DashboardPage';
import { apiBaseUrl } from './api/apiBaseUrl';

// The admin panel (event triggers + logs) and its Cognito login live in a
// separate chunk, so the public dashboard never downloads aws-amplify.
const AdminRoot = lazy(() => import('./admin/AdminRoot'));

// The admin toggle is hidden unless explicitly enabled at build time: set
// VITE_ENABLE_ADMIN=true in frontend/.env. This only hides UI; the backend
// enforces auth (Cognito authorizer + 'admin' group) on admin routes.
// Keeps a failed admin chunk load (e.g. offline) from taking down the dashboard.
class AdminErrorBoundary extends React.Component {
  state = { error: null };
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return <p role="alert" style={{ padding: '24px' }}>Couldn't load the admin panel: {this.state.error.message}</p>;
    }
    return this.props.children;
  }
}

const ADMIN_ENABLED = import.meta.env.VITE_ENABLE_ADMIN === 'true';
const PAGE_SIZE = 500; // backend caps limit at 500

export default function App() {
  const [theme, setTheme] = useState(localStorage.getItem('theme') || 'dark');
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
        const response = await fetch(
          `${apiBaseUrl}/skin-data/items?limit=${PAGE_SIZE}&offset=${offset}`
        );
        if (!response.ok) throw new Error(`Request failed: ${response.status}`);
        const data = await response.json();
        total = data.total ?? 0;
        const page = data.items ?? [];
        if (page.length === 0) break;
        items.push(...page);
        offset += page.length;
      }
      setPrices(items);
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    fetchPrices();
  }, []);

  return (
    <div className="app-container">
      <Header
        theme={theme}
        toggleTheme={() => setTheme(t => t === 'light' ? 'dark' : 'light')}
        setShowAdmin={setShowAdmin}
        showAdminToggle={ADMIN_ENABLED}
      />
      {ADMIN_ENABLED && showAdmin ? (
        <AdminErrorBoundary>
          <Suspense fallback={<p style={{ padding: '24px' }}>Loading admin panel…</p>}>
            <AdminRoot />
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
