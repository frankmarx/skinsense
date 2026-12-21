import React from 'react';
import { useAccount } from '../account/AccountProvider';
import { useAuth } from '../auth/AuthProvider';
import { AccountLayout } from '../components/account/AccountLayout';
import { Fact } from '../components/account/Fact';

const formatDate = (value) => (value ? new Date(value).toLocaleDateString() : null);

/**
 * /account: the signed-in user's profile. Name and email show at once from
 * the ID token; the account row (AccountProvider) adds the "member since"
 * date. Subscription details will join this page once
 * Stripe is in (docs/flows/accounts.md).
 */
export function AccountPage() {
  const { user, signOut } = useAuth();
  const { account, error } = useAccount();
  const name = account?.name ?? user.name;
  const email = account?.email ?? user.email;

  return (
    <AccountLayout eyebrow="Your account" title={name && `Hey, ${name}`} showBrand={false} wide>
      <section className="panel">
        <h3 className="panel-title">Account</h3>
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
        <button type="button" className="btn btn-secondary" onClick={signOut}>
          Sign out
        </button>
      </div>
    </AccountLayout>
  );
}
