import { confirmResetPassword, resetPassword } from 'aws-amplify/auth';

/**
 * Plain-language messages for the Cognito errors the "Forgot your password?"
 * flow hits most. Cognito's own messages (e.g. "Cannot reset password for the
 * user as there is no registered/verified email or phone_number") don't tell
 * the user what to do next.
 *
 * Each entry matches on the error name and, where one name covers several
 * cases, on part of Cognito's message.
 */
const RESET_ERRORS = [
  {
    name: 'InvalidParameterException',
    match: 'no registered/verified email',
    // With "prevent user existence errors" on, Cognito also returns this for
    // emails that have no account, so the message covers both cases.
    message:
      "We couldn't send a reset code to that email. Check it's the email your account uses. " +
      'If it is, ask an admin to mark your email as verified.',
  },
  {
    name: 'NotAuthorizedException',
    match: 'current state',
    // Admin-created users keep FORCE_CHANGE_PASSWORD until their first sign-in.
    message:
      'This account still has its temporary password. Sign in with the temporary password from ' +
      'your invitation email to set a new one, or ask an admin to resend the invitation.',
  },
  {
    name: 'UserNotFoundException',
    message: 'No account uses that email.',
  },
  {
    name: 'LimitExceededException',
    message: 'Too many reset attempts. Wait 15 minutes and try again.',
  },
  {
    name: 'CodeDeliveryFailureException',
    message: "The reset code couldn't be emailed. Try again in a few minutes.",
  },
  {
    name: 'ExpiredCodeException',
    message: 'That code has expired. Go back to sign in and request a new one.',
  },
  {
    name: 'CodeMismatchException',
    message: "That code doesn't match. Check the latest email and try again.",
  },
];

/** Rethrows a Cognito error with a friendlier message, keeping its name. */
function friendlyError(err) {
  const entry = RESET_ERRORS.find(
    ({ name, match }) => err?.name === name && (!match || err?.message?.includes(match)),
  );
  if (!entry) return err;
  const friendly = new Error(entry.message);
  friendly.name = err.name;
  friendly.cause = err;
  return friendly;
}

/**
 * Drops stray spaces from a pasted email. Case is left alone: sign-in doesn't
 * change it either, and a case-sensitive pool would treat it as another user.
 */
const normalizeEmail = (username) => username.trim();

/**
 * Authenticator `services` overrides for the forgot-password flow: send the
 * reset code, then confirm it with the new password. Same Amplify calls as the
 * defaults, with the email normalized and errors made readable.
 */
export const passwordResetServices = {
  async handleForgotPassword({ username, ...rest }) {
    try {
      return await resetPassword({ username: normalizeEmail(username), ...rest });
    } catch (err) {
      console.error('Password reset request failed', err);
      throw friendlyError(err);
    }
  },
  async handleForgotPasswordSubmit({ username, ...rest }) {
    try {
      return await confirmResetPassword({ username: normalizeEmail(username), ...rest });
    } catch (err) {
      console.error('Password reset confirmation failed', err);
      throw friendlyError(err);
    }
  },
};
