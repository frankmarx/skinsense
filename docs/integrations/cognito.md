# Cognito

The user pool settings the app depends on, and how to add users. How sign-in works at runtime is in [flows/sign-in.md](../flows/sign-in.md).

Each stage's pool and app client IDs are `COGNITO_USER_POOL_ID` and `COGNITO_CLIENT_ID` in `backend/.chalice/config.json`. The frontend gets them from `GET /config`, so there is no Amplify CLI, no `amplify/` folder and no build-time Cognito config.

## Required settings

- **Self sign-up disabled:** "Only allow administrators to create users".
- **App client:** public (no secret), with `ALLOW_USER_SRP_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`.
- **`admin` group:** members get the admin console and admin routes.

For "Forgot your password?" to work:

- **Account recovery:** "Email only" (Sign-in experience > Account recovery), with self-service recovery on.
- **Attribute verification:** "Send email message, verify email address" (Sign-up experience > Attribute verification and user account confirmation). Without it, Cognito answers every reset request with "no registered/verified email".
- **Verified email on each user:** `email_verified` = true.

## Adding a user or admin

1. AWS console > Cognito > the stage's user pool > Users > Create user. Enter the email, send an invitation (or set a temporary password) and tick "Mark email address as verified".
2. For an admin, open the user > Group memberships > Add user to group > `admin`.
3. The user signs in and sets a new password.

A user created without a verified email can't reset their password: open the user > Edit > tick it. A user still on their temporary password (status "Force change password") can't reset either: they sign in with the temporary password first, or an admin resends the invitation.

## Deploy requirement

`build_cognito_authorizer()` runs at import time, so `chalice deploy` and `chalice local` fail with a `RuntimeError` if `COGNITO_USER_POOL_ID` or `AWS_ACCOUNT_ID` is missing. This is intentional: deploying admin and user routes without an authorizer would leave them unprotected.
