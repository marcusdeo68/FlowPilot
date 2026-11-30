# FlowPilot pilot launch checklist

Work through this list before inviting friends. Owner actions are marked
**(owner)**. Record dates and results in [STATUS](STATUS.md). Don't paste
secrets or personal details here.

## 1. Deployment settings (Railway)

- [ ] **(owner)** FlowPilot service variables include:
  - `FLOWPILOT_SESSION_HOURS=12` ([0059](implementation/0059-all-day-sign-in.md))
  - `FLOWPILOT_LOGIN_END_SESSION_URL`, already set
    ([0058](implementation/0058-provider-sign-out-and-account.md))
- [ ] **(owner)** Confirm Railway PostgreSQL is version 13 or later. Migrations
  0014 and 0015 need it.
  - In the Railway dashboard, open the Postgres service and run
    `SHOW server_version;` in its Data or Query tab.
  - Or open the FlowPilot service shell and run
    `python -c "from sqlalchemy import text; from flowpilot_api.storage import create_database_engine as c; print(c().connect().execute(text('SHOW server_version')).scalar())"`.
- [ ] **(owner)** Check whether your plan includes database backups, and how
  long they are kept. Note the answer here, because the privacy notice
  depends on it.
- [x] The database is private. Verified 2026-11-30 with the Railway CLI:
  - the app's `FLOWPILOT_DATABASE_URL` uses `postgres.railway.internal`;
  - the Postgres service has no public TCP proxy.

  Recheck after any Railway networking change (FP-043).
- [ ] **(owner)** Turn on Serverless (App Sleeping) for the FlowPilot service,
  then measure cold starts (FP-044):
  1. Leave the app idle for at least 10 minutes.
  2. Run `python -m flowpilot_api.check_railway https://flowpilot-production-c03bef64.up.railway.app`
     and note how long it takes. Repeat three times.
  3. After a week, read the project **Usage** page and record the combined app
     and database usage.
- [ ] **(owner)** Teardown rehearsal:
  1. Create a throwaway Railway environment.
  2. Delete it.
  3. Confirm its volume is gone.

## 2. Identity (Auth0)

- [ ] **(owner)** The sign-in page shows **Forgot password?**, and the reset
  email reaches a test address. Auth0's built-in email is rate-limited, which
  is fine for 10 or fewer friends.
- [ ] **(owner)** In **Security → Attack Protection**, turn on brute-force
  protection and suspicious IP throttling.
- [ ] **(owner)** In **Settings → Advanced → Login Session Management**, set
  an idle timeout of about 3 days and an absolute timeout of about 7 days.
- [ ] **(owner)** Your own Auth0 dashboard login uses multi-factor
  authentication.
- [ ] **(owner)** Check the Free plan's monthly active user and email limits.

## 3. Live checks after each deploy

- [ ] `python -m flowpilot_api.check_railway <url>` passes all public checks.
- [ ] Sign in as test user 1 and check:
  - the header shows their ID;
  - the session survives 20 idle minutes;
  - **Sign out** asks for a password on the next sign-in.
- [ ] Test user 2 cannot see user 1's work.
- [ ] **Your data:** the download works; a test member can leave a shared test
  workspace; a sole-member test workspace can be deleted.
- [ ] On a phone: sign in, create a task, and sign out.

## 4. Inviting friends

- [ ] Start with two friends and follow the [pilot guide](PILOT_GUIDE.md)
  runbook.
- [ ] Send each friend the privacy notice below, with the backup answer from
  section 1, and the feedback channel you will use.
- [ ] Ask them to use sample or low-stakes content only.

## Privacy notice (send to each friend)

> FlowPilot is a small personal pilot.
>
> **Sign-in.** Auth0, the sign-in provider, stores your email address and a
> hash of your password. FlowPilot never sees your password.
>
> **What FlowPilot stores.** FlowPilot stores what you enter: tasks, events,
> notes, and sources. It also keeps sign-in records: sign-in attempts for 7
> days after they expire, and sessions for 30 days after they end.
>
> **Who can see it.** I run the database and can technically read it, so
> please don't add anything sensitive.
>
> **Your controls.** In **Your data** you can:
> - download a copy;
> - leave a shared workspace, which deletes your private notes and items
>   there;
> - delete a workspace where you are the only member.
>
> Backups, if enabled, may keep deleted data until they expire: [fill in from
> section 1]. The pilot may be wiped when it ends.
>
> **Help.** Ask me if you want your account removed.
