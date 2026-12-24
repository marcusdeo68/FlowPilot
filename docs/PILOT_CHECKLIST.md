# FlowPilot pilot launch checklist

Work through this list before inviting friends. Owner actions are marked
**(owner)**. Record dates and results in [STATUS](STATUS.md). Don't paste
secrets or personal details here.

## 1. Deployment settings (Railway)

- [x] FlowPilot service variables include (verified 2026-11-30):
  - `FLOWPILOT_SESSION_HOURS=12` ([0059](implementation/0059-all-day-sign-in.md)),
    set by the owner; the redeploy that followed succeeded
  - `FLOWPILOT_LOGIN_END_SESSION_URL`, already set
    ([0058](implementation/0058-provider-sign-out-and-account.md))
  - `FLOWPILOT_DATABASE_POOL=disabled`, already set (verified with the Railway
    CLI on 2026-11-30). Without it, held database connections can keep the
    app from sleeping ([0033](implementation/0033-idle-database-connections.md)).
    Confirm it before turning on Serverless.
- [ ] Optional write limits ([0077](implementation/0077-write-rate-limits.md)).
  Leave `FLOWPILOT_WRITE_LIMIT_PER_MINUTE` (default 120, allowed 10 to
  10,000) and `FLOWPILOT_WRITE_LIMIT_PER_DAY` (default 2,000, allowed 100 to
  1,000,000 and at least the per-minute value) unset unless friends hit the
  limit. An invalid value stops the app at startup. Write-limit counters are
  removed when you run `python -m flowpilot_api.purge_expired`
  ([pilot guide](PILOT_GUIDE.md#clean-up-old-records)).
- [ ] Before Slack import is on, set up the weekly cleanup job and test its failure email
  ([pilot guide](PILOT_GUIDE.md#clean-up-old-records)).
- [x] Railway PostgreSQL is version 13 or later. Migrations 0014 and 0015 need
  it, and the live readiness check passes only after they apply (2026-11-30).
  To check directly:
  - In the Railway dashboard, open the Postgres service and run
    `SHOW server_version;` in its Data or Query tab.
  - Or open a shell inside the running FlowPilot container (`railway ssh`,
    not a local `railway shell`, where the private host does not resolve) and run
    `python -c "from sqlalchemy import text; from flowpilot_api.storage import create_database_engine as c; print(c().connect().execute(text('SHOW server_version')).scalar())"`.
- [x] Database backups: **none**. The Postgres service's Backups tab showed no
  backups (owner, 2026-11-30). Deleted data is gone immediately, and a lost
  volume cannot be restored. The privacy notice says so.
- [x] The database is private. Verified 2026-11-30 with the Railway CLI:
  - the app's `FLOWPILOT_DATABASE_URL` uses `postgres.railway.internal`;
  - the Postgres service has no public TCP proxy.

  Recheck after any Railway networking change (FP-043).
- [x] Serverless (App Sleeping) is on for the FlowPilot service
  (`deploy.sleepApplication: true` in the Railway environment config,
  2026-11-30). The database service does not sleep.
- [x] Measure pilot latency and usage (FP-044, resolved 2026-12-14). On 2026-11-30, three runs after
  15 idle minutes took 5.5 s, 4.8 s and 5.3 s for the whole check, against 2.4 s
  and 2.9 s warm. Sleep was unconfirmed. Three signed-in Edge trials on
  2026-12-06 UTC had a median of **0.914 s**. A usage reading after 13.9 days
  showed about $0.016 per day, close to the $0.0185 baseline
  ([STATUS](STATUS.md#resolved-setup-and-behavior-issues)). On 2026-12-21 a cold
  request took 9.3 s against 0.2 s warm; cost fits the Free plan; the memory fit is
  unresolved because the readings disagree
  ([0124](implementation/0124-railway-measurement.md)). Follow the
  [pilot measurement procedure](implementation/0080-pilot-measurements.md)
  for paired public checks, the signed-in trial, and seven-day usage snapshots.
- [x] Teardown rehearsal (2026-11-30, Railway CLI):
  1. Create a throwaway Railway environment that includes a Postgres service
     with a volume.
  2. Delete the environment.
  3. Confirm its volume is gone. Deleting the environment removed the
     volume's instance (its data) and the service, but left an empty volume
     record in the project. Delete that record too, with the GraphQL
     `volumeDelete` mutation or in the dashboard, then list the project's
     volumes to confirm only production's remains.

- [ ] **(owner, optional)** AI task suggestions ([0068](implementation/0068-ai-task-suggestions.md)).
  Leave `FLOWPILOT_AI_SUGGESTIONS` unset (off) unless you decide to offer it.
  To turn it on:
  1. Re-read Anthropic's current data retention, training terms, and Claude
     Haiku 5.5 price (links in [SECURITY](SECURITY.md#anthropic-model-provider-for-ai-task-suggestions-0068)).
  2. In the Anthropic Console, create a dedicated workspace, set its monthly
     spend limit (for example $5), and create one API key there (not an Admin key).
  3. Set the Railway variables `FLOWPILOT_ANTHROPIC_API_KEY`,
     `FLOWPILOT_AI_PRICE_INPUT_USD_PER_MTOK`,
     `FLOWPILOT_AI_PRICE_OUTPUT_USD_PER_MTOK`, optionally
     `FLOWPILOT_AI_MONTHLY_BUDGET_USD` (default 5) and
     `FLOWPILOT_AI_DAILY_LIMIT` (default 20), then
     `FLOWPILOT_AI_SUGGESTIONS=1`. Do not set `ANTHROPIC_LOG` or
     `ANTHROPIC_CUSTOM_HEADERS` (startup refuses them).
  4. Add the "Optional AI suggestions" paragraph to the privacy notice you
     send, and run the live AI check in section 3.
  5. Optional, later: AI-written reply text ([0121b](implementation/0121b-ai-reply-drafts.md)).
     The owner approved its notice on 2026-12-19 (version 2). To turn it on, set
     `FLOWPILOT_AI_REPLIES=1` (needs AI suggestions and Gmail drafts too). A changed notice
     needs the owner's approval again.

## 2. Identity (Auth0)

- [x] The sign-in page shows **Reset password** (seen 2026-12-14), and the reset email
  reached the owner's test address (2026-11-30). Auth0's built-in email is rate-limited, which
  is fine for 10 or fewer friends.
- [x] In **Security → Attack Protection**, brute-force protection (block
  after 10 attempts, notify the user) and suspicious IP throttling are on.
  Read with the Auth0 CLI on 2026-11-30; both were already enabled.
- [x] In **Settings → Advanced → Login Session Management**, the idle timeout
  is 72 hours and the absolute timeout is 168 hours (set and read back with the
  Auth0 CLI on 2026-11-30; they were unset, so Auth0 defaults applied).
- [x] Your own Auth0 dashboard login uses multi-factor
  authentication. The owner signs in with a Google account that has 2-step
  verification. If you ever add a password login to the dashboard, enroll MFA
  for it.
- [ ] **(owner)** Check the Free plan's monthly active user and email limits.

## 3. Live checks after each deploy

- [ ] `python -m flowpilot_api.check_railway <url>` passes all public checks.
- [ ] Sign in as test user 1 and check:
  - the sidebar shows their name, or their sign-in ID if they have not added one;
  - the session survives 20 idle minutes;
  - **Sign out** asks for a password on the next sign-in.
- [ ] Test user 2 cannot see user 1's work.
- [ ] **Your data:** the download works; a test member can leave a shared test
  workspace; a sole-member test workspace can be deleted.
- [ ] On a phone: sign in, create a task, and sign out. (Owner confirmed the
  site works on a phone, 2026-11-30.)
- [ ] **Feedback:** as a test user, send a message under **Feedback**. In
  `railway ssh`, `python -m flowpilot_api.list_feedback --limit 5` shows it.
  Delete it in the app, run the command again, and confirm it is gone. Then
  send one more and remove it with
  `python -m flowpilot_api.delete_feedback --subject '<test user subject>'`.
- [ ] **Request size** ([0069](implementation/0069-request-body-limits.md)):
  without signing in, POST 70,000 bytes to `/api/v2/feedback`, once with
  `Content-Length` and once chunked. Both must return 413 with
  `connection: close`. A small anonymous POST there with the JSON body `{}`
  must return 401.
- [ ] **AI suggestions (only if enabled):** as a test user, open **Private
  inbox**, choose **Turn on AI suggestions**, paste "I'll send the test report
  by Friday. Maybe we should repaint.", and choose **Suggest tasks**. Expect
  "1 suggestion added to your inbox…" and a pending suggestion "Send the test
  report". Accept it and find it in Work items. Choose **Turn off AI
  suggestions**. Confirm the request appears in the Anthropic Console usage
  and the cost is within the spend limit. With the feature off, the panel is
  not shown.
- [ ] **AI suggestions from an email (only if AI and Gmail are enabled):** import a
  test email that says "Can you send me the room list by Friday? I'll book the
  catering." Open it and choose **Suggest tasks with AI**. Expect one suggestion about
  the room list and none about the catering, which is the sender's task.
- [ ] **Gmail, Calendar, Slack and replies:** before offering any of them, run its part of
  the [live-test runbook](LIVE_TEST_RUNBOOK.md) with a test account.

## 4. Inviting friends

- [ ] Start with two friends and follow the [pilot guide](PILOT_GUIDE.md)
  runbook.
- [ ] Send each friend the privacy notice below. Feedback goes through the
  in-app **Feedback** button; read it with `list_feedback` (see the
  [pilot guide](PILOT_GUIDE.md#read-feedback)), because nothing alerts you.
- [ ] Ask them to use sample or low-stakes content only.
- [ ] Send the welcome message below with the privacy notice.

## Welcome message (send to each friend)

> Hi! You're invited to try FlowPilot, a small planner I'm building. It keeps
> tasks, events and notes in one place, and works on your phone and computer.
>
> **FlowPilot keeps no backups.** If something goes wrong with the database,
> your data can be lost. Use sample or low-stakes content, and download
> anything you want to keep: under **Your data**, choose **Download my data**.
>
> 1. Open https://flowpilot-production-c03bef64.up.railway.app and choose
>    **Sign in**. The first load can take a few seconds while the app wakes up.
> 2. I've added your email address to Auth0, the sign-in service. On its
>    sign-in page, choose **Reset password** and enter that address to set
>    your own password, then sign in with it.
> 3. Create your workspace, then choose **Help** at the top of the page for a
>    short guide.
>
> Use **Feedback** at the top of the page to tell me what works and what
> doesn't. Only I read it. Please read the privacy notice below before you
> start.

## Privacy notice (send to each friend)

> FlowPilot is a small personal pilot.
>
> **Sign-in.** Auth0, the sign-in provider, stores your email address and a
> hash of your password, plus its own sign-in logs, which may include your IP
> address and device. FlowPilot never sees your password.
>
> **What FlowPilot stores.** FlowPilot runs on Railway, which hosts the app and
> its database. Railway's network may log request details such as IP address
> and page path. FlowPilot stores what you enter (tasks (including checklist
> steps and repeat settings), events, notes, and sources) and each workspace's history, which is kept while the workspace
> exists. It also keeps an account record that links a random FlowPilot user ID
> to your Auth0 account, and your workspace memberships and invitations. If you
> add your name under **Invitations**, FlowPilot keeps it until you change or
> clear it, or your account is removed. It can be any name you like. FlowPilot
> does not take it from Auth0. It also
> keeps sign-in records: sign-in attempts for at least 7 days after they expire,
> and sessions for at least 30 days after they end. They are removed at the
> next cleanup after that. It also keeps feedback you send, until you delete it
> under **Feedback**, your account is removed, or the pilot ends; only I read
> it. FlowPilot also counts how many changes each account makes per minute and
> per day (a count and start time, no content) to keep the shared app
> responsive; each count is removed at the next cleanup
> once a day has passed since its daily window ended.
>
> **In your browser.** Whether reminders are on, your reminder settings, and
> which reminders you snoozed or dismissed are kept in your browser, not on
> FlowPilot's server, without any titles. Sign out removes them. Reminders
> show only while FlowPilot is open on your screen. If you turn on
> **Background notifications**, your browser may also show a notification
> saying only "You have a reminder", with no titles, while FlowPilot is open in
> a tab, even one in the background. It may stay in your device's notification
> history. FlowPilot sends nothing to Google, Mozilla, Apple or any other push
> service, and nothing arrives when FlowPilot is closed.
>
> **Optional AI suggestions.** If I turn this on, **Private inbox** offers
> "Suggest tasks from text". Nothing is sent unless you turn it on and then
> choose **Suggest tasks** for that text. Each time, the text you pasted (up to
> 2,000 characters) and your local date go to Anthropic, the AI provider, which
> returns suggested tasks. No FlowPilot name or account ID is sent. If you import Gmail
> emails, you can also choose **Suggest tasks with AI** on one of them; that email's
> sender, date, subject and text are then sent the same way. Anthropic's
> current terms say it does not train on this data and deletes API inputs and
> outputs within 30 days, longer only if flagged for misuse or required by law.
> Suggestions appear in your inbox and become tasks only if you accept them;
> the pasted text is saved with each suggestion, like a source you add; you can
> delete it in **Private inbox** while no task uses it. Suggestions from an email are
> deleted with the email. For
> each request FlowPilot keeps usage details (time, model, token counts, cost,
> result), never the text, for 90 days, or until your account is removed;
> they are in your download. Turn it off with **Turn off AI suggestions**.
>
> **Optional Gmail import.** If I turn this on, **Private inbox** offers
> "Connect Gmail". Google's permission covers reading your whole mailbox, but
> FlowPilot only reads emails you give the label **FlowPilot**, and only when you
> choose **Import labelled emails**. It never sends, changes or deletes email.
> It copies each email's sender, subject, date and text (up to 2,000 characters
> in all, no attachments) into your Private inbox, where only you can see it unless
> you share it with a task. Imported emails that no task uses are deleted after
> 90 days, when you next import or when I run the cleanup, as long as you can still
> add items in that workspace. **Disconnect Gmail**
> removes the access but keeps emails you already imported; you can delete those
> yourself.
>
> **Optional Google Calendar import.** If I turn this on, **Private inbox** offers
> "Connect Google Calendar". Google's permission covers the events on calendars you
> own, but FlowPilot only reads your main calendar, and only when you choose **Import
> next 14 days**. It never changes your calendar. It copies each event's title, time
> and location into the open workspace as a private event that only you can see
> unless you share it. Descriptions, guests and meeting links are not copied.
> **Disconnect Google Calendar** removes the access but keeps events you already
> imported; you can cancel and delete those yourself.
>
> **Optional Slack import.** If I turn this on, **Private inbox** offers "Connect Slack"
> for one Slack workspace. Slack's permission covers every message you react to, but
> FlowPilot only keeps messages you mark with 📥 (`:inbox_tray:`), and only when you
> choose **Import marked messages**. Others in Slack can see your reaction. It never
> posts in Slack. It copies the message's text, date and link, not who wrote it, into
> your Private inbox. Messages can be private, so mark only what you may copy.
> **Disconnect Slack** deletes the imported messages from FlowPilot, also where you
> shared them, but keeps tasks you made from them.
>
> **Where you left off.** Your browser also remembers which workspace and view
> you used last, without any titles, so FlowPilot reopens there. Sign out
> removes it.
>
> **Who can see it.** People who are in a shared workspace with you can see
> your name, if you added one, and your FlowPilot user ID. People you have only
> exchanged an invitation with cannot see your name. If you leave or are
> removed, people there no longer see your name, only your user ID beside things
> you did. The workspace's owners also still see your user ID in the list of
> members, marked as inactive. FlowPilot does not check names. I run the
> database and can technically read it, so please don't add anything sensitive.
>
> **Your controls.** In **Your data** you can:
> - download a copy;
> - leave a shared workspace. This deletes your private notes, items, and
>   sources there. Shared items you added (with their checklists), sources you
>   shared as evidence on shared items, and the workspace's history stay with
>   the workspace;
> - delete a workspace where you are the only member. This removes everything
>   in it except a small record of its ID, who deleted it, and when.
>
> Under **Invitations**, you can change or clear your name at any time.
> FlowPilot does not keep your earlier names.
>
> In **Notes**, you can also permanently delete a note after archiving it.
> Copies you sent to **Private inbox** stay there. In **Work items**, you can
> permanently delete a private task or event after canceling it. Its sources
> stay in **Private inbox**, and shared items cannot be deleted. In **Private
> inbox**, you can permanently delete a source no task uses; its suggestion goes
> too. Each AI suggestion keeps its own copy of the pasted text.
>
> There are no database backups, so deleted data is not kept in any backup.
> Data could also be lost if the database fails, so download anything you want to
> keep. The pilot may be wiped when it ends.
>
> **Help.** Ask me if you want your account removed. Before you ask, download
> anything you want to keep, leave each shared workspace, and delete each
> workspace where you are the only member, including your own private one. If
> you are the only owner of a shared workspace, make someone else an owner
> first. Anything you skip stays in the database. I'll then block or delete your
> Auth0 account (blocking keeps your email there), end your sessions, and
> delete any feedback you sent and your AI suggestion settings and usage
> records. Your account record and random user ID remain, attached to
> the shared items you added.
