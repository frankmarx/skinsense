import React, { useState } from 'react';
import { Link, Navigate, useLocation, useSearchParams } from 'react-router-dom';
import { safeNext, useAuth } from '../auth/AuthProvider';
import { completeNewPassword, signIn } from '../auth/cognito';
import { AccountLayout } from '../components/account/AccountLayout';
import { FormMessage } from '../components/forms/FormMessage';
import { PasswordFields } from '../components/forms/PasswordFields';
import { SubmitButton } from '../components/forms/SubmitButton';
import { TextField } from '../components/forms/TextField';
import { useAsyncAction } from '../hooks/useAsyncAction';

/**
 * /sign-in: email + password, then on to ?next= (the page that sent them
 * here) or the homepage. Users an admin created get a second step to replace
 * their temporary password. Already signed in = straight to ?next=.
 */
export function SignInPage() {
  const { ready, user, refresh } = useAuth();
  const { state } = useLocation();
  const [searchParams] = useSearchParams();
  const next = safeNext(searchParams.get('next'));
  const [form, setForm] = useState({ email: '', password: '', newPassword: '', confirm: '', name: '' });
  const [challenge, setChallenge] = useState(null);
  const { busy, error, run } = useAsyncAction();

  if (ready && user) return <Navigate to={next} replace />;

  const update = (patch) => setForm((current) => ({ ...current, ...patch }));

  function handleSignIn(event) {
    event.preventDefault();
    run(async () => {
      const result = await signIn({ email: form.email, password: form.password });
      if (result) setChallenge(result);
      else await refresh();
    });
  }

  function handleNewPassword(event) {
    event.preventDefault();
    run(async () => {
      await completeNewPassword({
        email: form.email,
        password: form.newPassword,
        session: challenge.session,
        name: form.name.trim() || undefined,
      });
      await refresh();
    });
  }

  if (challenge) {
    return (
      <AccountLayout
        eyebrow="Account"
        title="Set a new password"
        lede="You signed in with a temporary password. Choose your own to continue."
      >
        <form className="account-form" onSubmit={handleNewPassword}>
          {challenge.needsName && (
            <TextField
              id="new-password-name"
              label="Name"
              value={form.name}
              onChange={(name) => update({ name })}
              autoComplete="name"
              required
            />
          )}
          <PasswordFields
            idPrefix="new"
            password={form.newPassword}
            confirm={form.confirm}
            onChange={({ password, confirm }) =>
              update(password !== undefined ? { newPassword: password } : { confirm })
            }
          />
          <SubmitButton busy={busy} busyLabel="Saving…" disabled={form.newPassword !== form.confirm}>
            Save and sign in
          </SubmitButton>
        </form>
        <FormMessage error={error} />
      </AccountLayout>
    );
  }

  return (
    <AccountLayout eyebrow="Account" title="Sign in">
      <FormMessage notice={state?.notice} />
      <form className="account-form" onSubmit={handleSignIn}>
        <TextField
          id="signin-email"
          label="Email"
          type="email"
          value={form.email}
          onChange={(email) => update({ email })}
          autoComplete="username"
          autoCapitalize="none"
          required
        />
        <TextField
          id="signin-password"
          label="Password"
          type="password"
          value={form.password}
          onChange={(password) => update({ password })}
          autoComplete="current-password"
          required
        />
        <SubmitButton busy={busy} busyLabel="Signing in…">
          Sign in
        </SubmitButton>
      </form>
      <FormMessage error={error} />
      <p className="account-alt">
        <Link to="/forgot-password">Forgot your password?</Link>
      </p>
      <p className="account-alt">
        New here? <Link to="/sign-up">Create an account</Link>
      </p>
    </AccountLayout>
  );
}
