# Accounts

How someone gets an account, where it is stored, and how Stripe will attach to it. Token checks on every request are in [sign-in.md](sign-in.md); pool settings in [integrations/aws.md](../integrations/aws.md#cognito).

## Pages

All in `frontend/src/pages/`, calling Cognito directly through `frontend/src/auth/cognito.js` (the same setup as charonrecords).

- `/sign-up`: name, email and password, then the 6-digit code Cognito emails. Unconfirmed users can't sign in. Needs self-registration on in the pool.
- `/sign-in`: email and password, then back to `?next=` (only same-site paths). Users an admin created set a new password here first.
- `/forgot-password`: emails a code, then takes the code and a new password.
- `/account`: name, email, member-since date and sign out.
- `/settings`: night mode.

The person button in the header opens a menu with View Account, Settings, Control Center (admins only) and Sign out, and the name of whoever is logged in.

Signed-in users who open `/sign-up` or `/forgot-password` go to `/account`.

## The account row

1. The first signed-in page load calls `GET /me` with the ID token (`frontend/src/account/AccountProvider.jsx`); the header, `/account` and `/settings` share the answer.
2. `link_account` (`backend/chalicelib/accounts/service.py`) upserts `accounts.account` by `cognito_sub`, copying the email (lowercased) and name from the token. One statement, so two tabs can't create two rows.
3. `updated_at` moves only when the email or name changed.

Cognito stays the source of truth for passwords, groups and email verification. The row exists so our own tables can point at a person by `account_id`.

## Settings

Settings are saved on the account, so they follow the person to every device. Each is a true/false column on `accounts.account`, on by default, changed with `PATCH /me/settings`. If saving fails, the page switches back and shows an error.

- **Night mode** (`night_mode`). The toggle on `/settings` changes the look at once. The browser also keeps the last look in `localStorage` (`theme`), used until `GET /me` answers and on the signed-out pages.
- **Breakdown on the inventory page** (`show_breakdown`), changed with the button and the X on `/inventory`.

To add one: the column and its migration, `SETTINGS` in `accounts/service.py`, and the page that uses it.

## Decisions

- **Own schema.** Accounts live in `accounts`, not `skinsense` (skin data and run logs) or `public` (Postgres's default, where stray objects land). Later the pipeline's database role can be kept out of `accounts`.
- **Email is not unique.** A Cognito user who is deleted and signs up again keeps the email but gets a new `sub`, so a unique email would block them.
- **Rows are made on `GET /me`, not by a Cognito trigger.** No extra Lambda or IAM, and a user who never opens the app costs nothing.

## Stripe (planned, not built)

- `accounts.account.stripe_customer_id`: one Stripe customer per account, created at first checkout.
- `accounts.subscription`: `account_id` FK, `stripe_subscription_id` (unique), plan, Stripe status, `paid_through`, `cancel_at_period_end`, `last_event_at` (Stripe doesn't guarantee event order, so only newer events change state).
- `accounts.stripe_event`: one row per handled webhook event, keyed by the Stripe event ID, so a redelivered event is skipped.
- `GET /me` grows a `subscription` field, and `/account` shows the plan.

Before linking anything by email (for example, a checkout made before sign-up), require `email_verified`, or anyone could claim a purchase by signing up with someone else's address.
