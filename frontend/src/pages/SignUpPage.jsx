import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { confirmSignUp, resendCode, signUp } from '../auth/cognito';
import { AccountLayout } from '../components/account/AccountLayout';
import { CodeField } from '../components/forms/CodeField';
import { FormMessage } from '../components/forms/FormMessage';
import { PasswordFields } from '../components/forms/PasswordFields';
import { SubmitButton } from '../components/forms/SubmitButton';
import { TextField } from '../components/forms/TextField';
import { useAsyncAction } from '../hooks/useAsyncAction';

/**
 * /sign-up: step 1 creates the Cognito user, step 2 enters the code Cognito
 * emailed, which verifies the email and confirms the account (unconfirmed
 * users can't sign in). The account row in Postgres is created on the first
 * GET /me after sign-in. Needs self-registration on in the user pool.
 */
export function SignUpPage() {
  const [step, setStep] = useState('details'); // details | verify | done
  const [form, setForm] = useState({ name: '', email: '', password: '', confirm: '', code: '' });
  const [destination, setDestination] = useState('');
  const { busy, error, notice, setNotice, run } = useAsyncAction();

  const update = (patch) => setForm((current) => ({ ...current, ...patch }));

  function handleSignUp(event) {
    event.preventDefault();
    run(async () => {
      const result = await signUp({ email: form.email, password: form.password, name: form.name.trim() });
      setDestination(result.destination);
      setStep(result.userConfirmed ? 'done' : 'verify');
    });
  }

  function handleVerify(event) {
    event.preventDefault();
    run(async () => {
      await confirmSignUp({ email: form.email, code: form.code });
      setStep('done');
    });
  }

  function handleResend() {
    run(async () => {
      const sentTo = await resendCode({ email: form.email });
      setNotice(`New code sent to ${sentTo}.`);
    });
  }

  const ledes = {
    details: 'Track your CS2 inventory and prices across marketplaces.',
    verify: `We emailed a 6-digit code to ${destination}. Enter it to verify your account.`,
    done: 'Your account is verified. Sign in to get started.',
  };

  return (
    <AccountLayout eyebrow="Account" title={step === 'done' ? "You're in" : 'Create your account'} lede={ledes[step]}>
      {step === 'details' && (
        <form className="account-form" onSubmit={handleSignUp}>
          <TextField
            id="signup-name"
            label="Name"
            value={form.name}
            onChange={(name) => update({ name })}
            autoComplete="name"
            required
          />
          <TextField
            id="signup-email"
            label="Email"
            type="email"
            value={form.email}
            onChange={(email) => update({ email })}
            autoComplete="email"
            autoCapitalize="none"
            required
          />
          <PasswordFields idPrefix="signup" password={form.password} confirm={form.confirm} onChange={update} />
          <SubmitButton busy={busy} busyLabel="Creating account…" disabled={form.password !== form.confirm}>
            Create account
          </SubmitButton>
        </form>
      )}

      {step === 'verify' && (
        <form className="account-form" onSubmit={handleVerify}>
          <CodeField id="signup-code" value={form.code} onChange={(code) => update({ code })} />
          <SubmitButton busy={busy} busyLabel="Verifying…" disabled={form.code.length < 6}>
            Verify
          </SubmitButton>
          <button type="button" className="text-button" onClick={handleResend} disabled={busy}>
            Send a new code
          </button>
        </form>
      )}

      {step === 'done' && (
        <div className="account-form">
          <Link className="btn btn-primary form-submit" to="/sign-in">
            Sign in
          </Link>
        </div>
      )}

      <FormMessage error={error} notice={notice} />

      {step === 'details' && (
        <p className="account-alt">
          Already have an account? <Link to="/sign-in">Sign in</Link>
        </p>
      )}
    </AccountLayout>
  );
}
