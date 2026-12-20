import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { authFetch } from '../api/authFetch';
import { useAuth } from '../auth/AuthProvider';
import { AccountLayout } from '../components/account/AccountLayout';
import { Fact } from '../components/account/Fact';

const formatDate = (value) => (value ? new Date(value).toLocaleDateString() : null);

/**
 * /account: the signed-in user's profile. Name and email show at once from
 * the ID token; GET /me then creates or refreshes the account row and adds
 * the "member since" date. Subscription details will join this page once
 * Stripe is in (docs/flows/accounts.md).
 */
export function AccountPage() {
  const { user, signOut, sessionExpired } = useAuth();
  const [account, setAccount] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    authFetch('/me')
      .then((body) => !cancelled && setAccount(body))
      .catch((err) => {
        if (cancelled) return;
        if (err.status === 401) sessionExpired();
        else setError(`Couldn't load your account (${err.message}).`);
      });
    return () => {
      cancelled = true;
    };
    // Once per visit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const name = account?.name ?? user.name;
  const email = account?.email ?? user.email;

  return (
    <AccountLayout eyebrow="Your account" title={name ? `Hey, ${name}` : 'Your account'} showBrand={false} wide>
      <section className="panel">
        <h3 className="panel-title">Profile</h3>
        <dl className="account-facts">
          <Fact label="Name">{name}</Fact>
          <Fact label="Email">
            {email && `${email}${user.emailVerified ? '' : ' (not verified)'}`}
          </Fact>
          <Fact label="Member since">{formatDate(account?.created_at)}</Fact>
          <Fact label="Role">{user.isAdmin ? 'Admin' : null}</Fact>
        </dl>
        {error && (
          <p className="form-message error-text" role="alert">
            {error}
          </p>
        )}
      </section>
      <div className="action-row">
        {user.isAdmin && (
          <Link className="btn btn-secondary" to="/admin/actions">
            Admin panel
          </Link>
        )}
        <button type="button" className="btn btn-secondary" onClick={signOut}>
          Sign out
        </button>
      </div>
    </AccountLayout>
  );
}
