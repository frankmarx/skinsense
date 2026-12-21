import React, { useEffect, Suspense, lazy } from 'react';
import {
  RouterProvider,
  createBrowserRouter,
  Routes,
  Route,
  Navigate,
  Outlet,
  useLocation,
} from 'react-router-dom';
import { AccountProvider } from './account/AccountProvider';
import { Header } from './components/Header';
import { HomePage } from './home/HomePage';
import { InventoryPage } from './inventory/InventoryPage';
import { AuthProvider, RequireAuth, SignedOutOnly, useAuth } from './auth/AuthProvider';
import { SignInPage } from './pages/SignInPage';
import { SignUpPage } from './pages/SignUpPage';
import { ForgotPasswordPage } from './pages/ForgotPasswordPage';
import { AccountPage } from './pages/AccountPage';
import { SettingsPage } from './pages/SettingsPage';
import { ViewsPage } from './pages/ViewsPage';
import { ThemeProvider } from './theme/ThemeProvider';

// The Control Center (run controls, run log, pipeline health) lives in its own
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
      return <p role="alert" className="page error-text">Couldn't load the Control Center: {this.state.error.message}</p>;
    }
    return this.props.children;
  }
}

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
 * /sign-in, /sign-up and /forgot-password are open; every other page needs a
 * signed-in user (RequireAuth sends visitors to /sign-in and back again).
 * /admin pages are offered only to members of the `admin` group (the backend
 * enforces the group on admin routes either way).
 */
function Root() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <ScrollToTop />
        <Routes>
          <Route path="/sign-in" element={<SignInPage />} />
          <Route path="/sign-up" element={<SignedOutOnly><SignUpPage /></SignedOutOnly>} />
          <Route path="/forgot-password" element={<SignedOutOnly><ForgotPasswordPage /></SignedOutOnly>} />
          <Route
            element={
              <RequireAuth>
                <SignedInLayout />
              </RequireAuth>
            }
          >
            <Route path="/" element={<Navigate to="/home" replace />} />
            <Route path="/home" element={<HomePage />} />
            <Route path="/inventory" element={<InventoryRoute />} />
            {/* The inventory's old URL. */}
            <Route path="/inventory/items" element={<Navigate to="/inventory" replace />} />
            <Route path="/views" element={<ViewsPage />} />
            <Route path="/account" element={<AccountPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/admin" element={<AdminRoute />}>
              <Route index element={<Navigate to="actions" replace />} />
              <Route path="actions" element={<AdminActionsView />} />
              <Route path="health" element={<AdminHealthView />} />
            </Route>
            {/* Unknown paths go to the homepage. */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </AuthProvider>
    </ThemeProvider>
  );
}

function SignedInLayout() {
  return (
    <AccountProvider>
      <div className="app-container">
        <Header />
        <Outlet />
      </div>
    </AccountProvider>
  );
}

function InventoryRoute() {
  const { sessionExpired } = useAuth();
  return <InventoryPage sessionExpired={sessionExpired} />;
}

// Non-admins who open an /admin URL go home. Never return null here: React
// Router would then render the child view outside AdminPanel's Outlet, with no
// outlet context. RequireAuth already waits for the user, so `user` is set.
function AdminRoute() {
  const { user, signOut, sessionExpired } = useAuth();
  if (!user.isAdmin) return <Navigate to="/" replace />;
  return (
    <AdminErrorBoundary>
      <Suspense fallback={<p className="page muted">Loading Control Center…</p>}>
        <AdminConsole signOut={signOut} sessionExpired={sessionExpired} userLabel={user.email} />
      </Suspense>
    </AdminErrorBoundary>
  );
}
