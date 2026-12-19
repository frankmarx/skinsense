import React, { useState, useEffect, Suspense, lazy } from 'react';
import {
  RouterProvider,
  createBrowserRouter,
  Routes,
  Route,
  Navigate,
  useLocation,
} from 'react-router-dom';
import { Header } from './components/Header';
import { PriceGrid as DashboardPage } from './pages/DashboardPage';
import { authFetch } from './api/authFetch';
import { AuthGate } from './auth/AuthGate';

// The admin panel (run controls, run log, pipeline health) lives in its own
// chunk, loaded only when an admin opens an /admin URL.
const AdminConsole = lazy(() =>
  import('./admin/AdminConsole').then((module) => ({ default: module.AdminConsole })),
);
const AdminActionsView = lazy(() =>
  import('./pages/AdminPage').then((module) => ({ default: module.AdminActionsView })),
);
const AdminHealthView = lazy(() =>
  import('./pages/AdminPage').then((module) => ({ default: module.AdminHealthView })),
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

// One catch-all data route around the app, the same setup as charonrecords,
// so pages can use data-router hooks later.
const router = createBrowserRouter([{ path: '*', element: <Root /> }]);

export default function App() {
  return <RouterProvider router={router} />;
}

function ScrollToTop() {
  const { pathname } = useLocation();

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return null;
}

/**
 * Nothing renders until someone signs in: AuthGate shows the Cognito login
 * first, and the URL is kept, so signing in lands on the page that was asked
 * for. /admin pages are offered only to members of the `admin` group (the
 * backend enforces the group on admin routes either way).
 */
function Root() {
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

function SignedInApp({ email, isAdmin, sessionReady, signOut, sessionExpired, theme, toggleTheme }) {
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

  // Waits for the user's groups, then sends non-admins home.
  const adminOnly = (element) => {
    if (!sessionReady) return null;
    return isAdmin ? element : <Navigate to="/" replace />;
  };

  return (
    <div className="app-container">
      <ScrollToTop />
      <Header
        theme={theme}
        toggleTheme={toggleTheme}
        showAdminLink={isAdmin}
        userLabel={email}
        signOut={signOut}
      />
      <Routes>
        {/* Unknown paths go to the homepage, which is the item list for now. */}
        <Route path="/" element={<Navigate to="/inventory/items" replace />} />
        <Route
          path="/inventory/items"
          element={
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
          }
        />
        <Route
          path="/admin"
          element={adminOnly(
            <AdminErrorBoundary>
              <Suspense fallback={<p className="page muted">Loading admin panel…</p>}>
                <AdminConsole signOut={signOut} sessionExpired={sessionExpired} userLabel={email} />
              </Suspense>
            </AdminErrorBoundary>,
          )}
        >
          <Route index element={<Navigate to="actions" replace />} />
          <Route path="actions" element={<AdminActionsView />} />
          <Route path="health" element={<AdminHealthView />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </div>
  );
}
