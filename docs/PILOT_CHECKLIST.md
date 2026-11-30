# FlowPilot pilot launch checklist

Work through this list before inviting friends. Owner actions are marked
**(owner)**. Record dates and results in [STATUS](STATUS.md). Don't paste
secrets or personal details here.

## 1. Deployment settings (Railway)

- [ ] **(owner)** FlowPilot service variables include:
  - `FLOWPILOT_SESSION_HOURS=12` ([0059](implementation/0059-all-day-sign-in.md))
  - `FLOWPILOT_LOGIN_END_SESSION_URL`, already set
    ([0058](implementation/0058-provider-sign-out-and-account.md))
  - `FLOWPILOT_DATABASE_POOL=disabled`, already set (verified with the Railway
    CLI on 2026-11-30). Without it, held database connections can keep the
    app from sleeping ([0033](implementation/0033-idle-database-connections.md)).
    Confirm it before turning on Serverless.
- [ ] **(owner)** Confirm Railway PostgreSQL is version 13 or later. Migrations
  0014 and 0015 need it.
  - In the Railway dashboard, open the Postgres service and run
    `SHOW server_version;` in its Data or Query tab.
  - Or open a shell inside the running FlowPilot container (`railway ssh`,
    not a local `railway shell`, where the private host does not resolve) and run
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
     and note how long it takes.
  3. Repeat steps 1 and 2 until you have three measurements. Each run must follow an idle period,
     because a back-to-back run measures a warm app.
  4. For signed-in latency, after another idle period, sign in as a test user
     and note how long the workspace takes to show your workspaces.
  5. After a week, read the project **Usage** page and record the combined app
     and database usage.
- [ ] **(owner)** Teardown rehearsal:
  1. Create a throwaway Railway environment that includes a Postgres service
     with a volume.
  2. Delete the environment.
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
> hash of your password, plus its own sign-in logs, which may include your IP
> address and device. FlowPilot never sees your password.
>
> **What FlowPilot stores.** FlowPilot runs on Railway, which hosts the app and
> its database. Railway's network may log request details such as IP address
> and page path. FlowPilot stores what you enter (tasks, events, notes, and
> sources) and each workspace's history, which is kept while the workspace
> exists. It also keeps an account record that links a random FlowPilot user ID
> to your Auth0 account, and your workspace memberships and invitations. It also
> keeps sign-in records: sign-in attempts for at least 7 days after they expire,
> and sessions for at least 30 days after they end. They are removed at the
> next cleanup after that.
>
> **Who can see it.** I run the database and can technically read it, so
> please don't add anything sensitive.
>
> **Your controls.** In **Your data** you can:
> - download a copy;
> - leave a shared workspace. This deletes your private notes, items, and
>   sources there. Shared items you added, sources you shared as evidence on
>   shared items, and the workspace's history stay with the workspace;
> - delete a workspace where you are the only member. This removes everything
>   in it except a small record of its ID, who deleted it, and when.
>
> Backups, if enabled, may keep deleted data until they expire: [fill in from
> section 1]. The pilot may be wiped when it ends.
>
> **Help.** Ask me if you want your account removed. Before you ask, download
> anything you want to keep, leave each shared workspace, and delete each
> workspace where you are the only member, including your own private one. If
> you are the only owner of a shared workspace, make someone else an owner
> first. Anything you skip stays in the database. I'll then block or delete your
> Auth0 account (blocking keeps your email there) and end your sessions. Your account record and random user ID remain, attached to
> the shared items you added.
