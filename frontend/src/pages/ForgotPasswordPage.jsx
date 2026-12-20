import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { confirmForgotPassword, forgotPassword } from '../auth/cognito';
import { AccountLayout } from '../components/account/AccountLayout';
import { CodeField } from '../components/forms/CodeField';
import { FormMessage } from '../components/forms/FormMessage';
import { PasswordFields } from '../components/forms/PasswordFields';
import { SubmitButton } from '../components/forms/SubmitButton';
import { TextField } from '../components/forms/TextField';
import { useAsyncAction } from '../hooks/useAsyncAction';

/**
 * /forgot-password: step 1 emails a reset code, step 2 takes the code and a
 * new password. Needs a verified email on the user (see
 * docs/integrations/aws.md#cognito).
 */
export function ForgotPasswordPage() {
  const [step, setStep] = useState('email'); // email | reset | done
  const [form, setForm] = useState({ email: '', code: '', password: '', confirm: '' });
  const [destination, setDestination] = useState('');
  const { busy, error, notice, setNotice, run } = useAsyncAction();

  const update = (patch) => setForm((current) => ({ ...current, ...patch }));

  function handleSend(event) {
    event?.preventDefault();
    run(async () => {
      const sentTo = await forgotPassword({ email: form.email });
      setDestination(sentTo);
      if (step === 'reset') setNotice(`New code sent to ${sentTo}.`);
      setStep('reset');
    });
  }

  function handleReset(event) {
    event.preventDefault();
    run(async () => {
      await confirmForgotPassword({ email: form.email, code: form.code, password: form.password });
      setStep('done');
    });
  }

  const ledes = {
    email: "Enter your account's email and we'll send you a code.",
    reset: `We emailed a 6-digit code to ${destination}. Enter it with your new password.`,
    done: 'Your password is changed. Sign in with the new one.',
  };

  return (
    <AccountLayout eyebrow="Account" title="Reset your password" lede={ledes[step]}>
      {step === 'email' && (
        <form className="account-form" onSubmit={handleSend}>
          <TextField
            id="forgot-email"
            label="Email"
            type="email"
            value={form.email}
            onChange={(email) => update({ email })}
            autoComplete="username"
            autoCapitalize="none"
            required
          />
          <SubmitButton busy={busy} busyLabel="Sending…">
            Send code
          </SubmitButton>
        </form>
      )}

      {step === 'reset' && (
        <form className="account-form" onSubmit={handleReset}>
          <CodeField id="forgot-code" value={form.code} onChange={(code) => update({ code })} />
          <PasswordFields idPrefix="forgot" password={form.password} confirm={form.confirm} onChange={update} />
          <SubmitButton
            busy={busy}
            busyLabel="Saving…"
            disabled={form.code.length < 6 || form.password !== form.confirm}
          >
            Change password
          </SubmitButton>
          <button type="button" className="text-button" onClick={() => handleSend()} disabled={busy}>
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

      {step !== 'done' && (
        <p className="account-alt">
          <Link to="/sign-in">Back to sign in</Link>
        </p>
      )}
    </AccountLayout>
  );
}
