import React, { useState, useEffect } from 'react';
import { Header } from './components/Header';
import { AdminPanel } from './pages/AdminPage';
import { PriceGrid as DashboardPage } from './pages/DashboardPage';

// The admin panel (event triggers + logs) is hidden unless explicitly
// enabled at build time: set VITE_ENABLE_ADMIN=true in frontend/.env.
// The backend still enforces auth on the admin routes either way.
const ADMIN_ENABLED = import.meta.env.VITE_ENABLE_ADMIN === 'true';
const PAGE_SIZE = 500; // backend caps limit at 500

export default function App() {
  const [theme, setTheme] = useState(localStorage.getItem('theme') || 'dark');
  const [showAdmin, setShowAdmin] = useState(false);
  const [logs, setLogs] = useState([]);
  const [prices, setPrices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [sortBy, setSortBy] = useState('name-asc');

  const eventList = [
    { name: 'Sync Item Listings', event_type: 'etl_csfloat_item_listings' },
    { name: 'Test CSFloat Connection', event_type: 'etl_csfloat_test_connection' }
  ];

  const apiBaseUrl = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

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

  const fetchLogs = async () => {
    const response = await fetch(`${apiBaseUrl}/logs`);
    if (!response.ok) return;
    const data = await response.json();
    setLogs(data.logs ?? []);
  };

  // Load the log trail whenever the admin panel becomes visible.
  useEffect(() => {
    if (ADMIN_ENABLED && showAdmin) fetchLogs();
  }, [showAdmin]);

  const triggerEvent = async (eventType) => {
    if (!window.confirm(`Trigger ${eventType}?`)) return;
    await fetch(`${apiBaseUrl}/events/sync`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event_type: eventType })
    });
    fetchLogs();
  };

  return (
    <div className="app-container">
      <Header
        theme={theme}
        toggleTheme={() => setTheme(t => t === 'light' ? 'dark' : 'light')}
        setShowAdmin={setShowAdmin}
        showAdminToggle={ADMIN_ENABLED}
      />
      {ADMIN_ENABLED && showAdmin ? (
        <AdminPanel eventList={eventList} triggerEvent={triggerEvent} logs={logs} />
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
