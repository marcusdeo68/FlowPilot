# FlowPilot pilot guide

Owner: complete the [launch checklist](PILOT_CHECKLIST.md) before inviting anyone.

FlowPilot is a small, invite-only pilot. Use sample or low-stakes content only.
Nothing sensitive. The owner operates the database. Sign-in is handled by
Auth0, which holds your email address and password. FlowPilot never sees your
password.

## For friends

The same guide is in FlowPilot: choose **Help** in the sidebar or phone menu. A test
keeps its headings and labels in step with this section
([0107a](implementation/0107a-help-and-welcome.md)).

### Getting started

FlowPilot keeps your tasks, events and notes in one place. **Today** shows what
is due. Add work with **New task** or **New event**, and keep loose text in
**Notes** or **Private inbox**. FlowPilot reopens where you left off.

**FlowPilot keeps no backups.** Anything can be lost if the database fails.
Open **Settings**, then **Your data**. Choose **Download my data** for anything you want to keep.

Choose **Help** in the sidebar or phone menu to open this page again.

### First sign-in

1. Set your password. Use the email the owner arranged, or choose **Reset
   password** on the sign-in page.
2. Open `https://flowpilot-production-c03bef64.up.railway.app` and choose
   **Sign in**.
3. Enter your email and password on the Auth0 page, then choose **Continue
   sign-in** (or press Enter). You land in your workspace.
4. If the first load is slow, the app was asleep. Wait a few seconds.
5. If a page says a sign-in is already in progress, finish it in the other tab or
   wait up to 5 minutes, then choose **Sign in again**.

A sign-in lasts up to 12 hours. FlowPilot works on phones as well as computers.

### Your private workspace

On your first visit, FlowPilot suggests a workspace called **My workspace**.
Rename it if you like, then choose **Create workspace**. Only you can see it
unless you invite someone.

Choose **New workspace** to create another one. Open **Filters & search**
in Work items to find work by title or narrow the list by status, priority
or project. Closing the controls keeps those choices active. Choose a task or event to see its details.
Open **More actions** for available status, checklist, sharing and
cancellation options.

Use **Search work** or press Ctrl+K (Command+K on Mac) to find a task or
event by title across all statuses in the selected workspace. Escape
closes search without changing your list. Select a project in the sidebar
to see its unfinished work. **Clear filters** returns to the default list.

Use **Group loaded items** in the filters to group by status, priority or
project. Load more to include the next page. The circle beside a task
starts it, resumes it or completes it, according to its current status.
Choose the title to inspect the item. On a wide screen the editor opens
beside your list. Escape closes the details and returns to the row.

FlowPilot reopens where you left off in this browser: the same workspace,
view and Work items choices. **Sign out** forgets it.

To repeat a task, give it a due date and choose **Repeat**. Completing it
creates the next one, due one step later, with its checklist unchecked.

Completed something by mistake? Choose **Undo completion**, or filter Work
items by Completed and choose **Reopen task**.

On a phone, open **Menu** to switch views or access **Invitations** and
**Settings**. In Work items, **Due soon** shows unfinished tasks due from
today through the next six local dates. **High priority** shows unfinished
high-priority tasks.

Work items starts on **Unfinished** in **Task status**: open, active and
blocked tasks and upcoming events. Finished work moves out of the list; choose
**Any status** or **Completed** to see it again. **New task** on Today is due
today. To put tasks in order, choose **Due date** or **Priority** in **Sort by**; tasks
without a due date come last, and events are listed only under **Newest
first**.

To get rid of a note, archive it first, then open **Archived notes** and choose
**Delete permanently…**. This cannot be undone. Copies you already sent to
**Private inbox** with **Review as task** stay there.

To get rid of a private task or event made by mistake, cancel it first, choose
**Any status** or **Canceled** in **Task status**, then choose **Delete
permanently…** on it in **Work items**. This also deletes its
checklist and history, and cannot be undone. Sources stay in **Private inbox**.
Shared items cannot be deleted.

To get rid of something pasted into **Private inbox** by mistake, open it and
choose **Delete permanently…**. Its task suggestion goes too, and this cannot be
undone. A source that a task uses as evidence cannot be deleted until that task
is canceled and deleted. Each AI suggestion keeps its own copy of the pasted
text, so delete each one you want gone.

Open **Calendar** in the sidebar, or choose **Menu** on a phone.
Select a date to see events and unfinished tasks due that day in your
time zone. Choose a title to open it. **New event** starts on the selected
day. Check the times before saving. Use **Today** to return to the current
date. A plus sign after a count means that day may have more items.

Event times are always in your own time zone. If an event was set up in
another time zone, **Today** and the event's details also show the time
there, such as "10:00 AM in London". You edit an event in its own time zone.

If connections are enabled, open **Private inbox** to connect Gmail,
Google Calendar or Slack. Import emails labelled FlowPilot, the next
14 days of calendar events or Slack messages you marked with the inbox
tray reaction. Imports run when you choose them. Imported events appear
in Calendar. Saving an event here does not change Google Calendar.

To see your week at a glance, choose **Schedule** in **Work view**, then
**Week**. Each day lists its events (in your time zone) and the unfinished
tasks due that day; use **Previous week** and **Next week** to move, and choose
a title to open it.

### Join a shared workspace

1. Under **Invitations**, in the sidebar (inside Menu on phones), choose **Copy user ID** and send the ID to the
   workspace owner. It is not a password. It only lets them offer you an
   invitation.
2. When they say it is sent, reload FlowPilot or choose **Refresh
   invitations**. A notice above the workspace controls says an invitation is
   waiting: choose **Go to invitations**, then **Accept invitation**.
3. Switch between workspaces with the **Workspace** selector.

To add a name, type it in **Your name (optional)** under **Invitations** and choose
**Save name**. **Remove name** clears it, and **About your name** explains who can see it.
**Workspace access** lists the people in a workspace. Two people can use the same name, so
check the ID beside it.

### Your data

Open **Settings**, then **Your data**. Choose **Download my data** for a copy of what you can
see in the selected workspace. **Leave workspace…** is permanent: your
private notes, items, and sources there are deleted, and shared items you
added stay with the workspace. You cannot rejoin. The only owner of a
workspace cannot leave it. If you are the only member left, you can instead
delete the workspace by typing its name. This cannot be undone.

**AI quality** at the end of the page counts your own use of AI suggestions and replies, with
an estimate of what they cost. It cannot show tasks the AI missed.

The owner runs the database and can technically read it. The pilot keeps no
database backups ([checklist](PILOT_CHECKLIST.md)), so deleted data is gone at
once, but data can also be lost if the database fails: download anything you
want to keep.

### Reminders

Open **Settings** in the sidebar and choose **In-app reminders** to see tasks due today and events starting soon.
Under **Reminder settings**, choose tasks, events or both, a priority, how long
before an event to remind you, and how long **Snooze** lasts. **Remind about
due tasks** can start a task's reminder the day before, 2 days before or a week
before it is due. Dismissing that early heads-up still leaves the reminder on
the due date. FlowPilot
remembers these choices, and the reminders you snooze or dismiss, for each
workspace in this browser, across reloads and tabs.

Reminders appear only while FlowPilot is open and on screen. FlowPilot checks
every 30 seconds and as soon as you come back to the tab. To be told about a
reminder while FlowPilot is in a background tab or window, open **Reminder
settings** and choose **Background notifications**, then allow notifications
when your browser asks. The notification says only "You have a reminder";
click it to return to FlowPilot. It works only while FlowPilot is open in a
tab: nothing arrives while FlowPilot is closed, and most phones pause
background tabs. **Sign out** removes the saved reminder choices from this
browser and turns notifications off.

### On a shared computer

Choose **Sign out**. It also signs you out of Auth0. Then close the browser.

### Feedback

Choose **Feedback** in the sidebar or phone menu, pick a type, write your message,
and choose **Send feedback**. Only the owner reads it; workspace members never
see it. Tick **Include the screen I'm on** if it helps explain the problem.
Your messages are listed under **Your feedback**, where you can delete them.
You can send 10 messages a day and keep up to 50. A draft is cleared when you
sign out or your sign-in ends, so send it first. Don't include anything
sensitive.

### Suggest tasks from text (if the owner turned it on)

1. Open **Private inbox** and read the note under **Suggest tasks from text**.
2. Choose **Turn on AI suggestions** once.
3. Paste text, such as meeting notes, and choose **Suggest tasks**. Only then is
   that text sent to Anthropic.
4. Each suggestion appears in the inbox list. Open it, fix the title or date,
   then **Accept and create task** or **Dismiss suggestion**. Suggestions can be
   wrong, and nothing becomes a task until you accept it.

You can make 20 requests a day. If a request seems lost, choose **Suggest
tasks** again with the same text; FlowPilot will not add the suggestions twice.
Choose **Turn off AI suggestions** to stop sending anything.

If you import emails from Gmail, open one in **Private inbox** and choose **Suggest
tasks with AI**. That sends this one email, with its sender, date and subject, to
Anthropic. If it finds several tasks, choose each one under the email to review it.

## Owner runbook

### Add a friend

1. Open the Auth0 Dashboard. Go to **User Management**, then **Users**, then
   **Create User**.
2. Choose the `Username-Password-Authentication` connection. Enter the friend's
   email and a long random password that you never share.
3. Ask the friend to use **Reset password** on the sign-in page to set their
   own password.

### Invite a friend to a shared workspace

1. The friend sends you their user ID (see "Join a shared workspace" above).
2. Open the workspace. Go to **Workspace access**, then **Invite user**.
3. Paste the ID, choose **Member** or **Observer**, and send.
4. The friend accepts.

### Clean up old records

**Every week (0120).** A GitHub Actions job can start the cleanup. Set it up once, before
you turn Slack import on:

1. Create a key and save it in your password manager. Never put it in a chat or a file:
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`
2. Railway, the FlowPilot service, **Variables**: add `FLOWPILOT_CLEANUP_KEY`.
3. GitHub, the repository's **Settings > Secrets and variables > Actions**: add the secrets
   `FLOWPILOT_CLEANUP_KEY` (the same value) and `FLOWPILOT_CLEANUP_ORIGIN` (the site's
   address, `https://….up.railway.app`, without a slash at the end).
4. GitHub, your account's **Settings > Notifications > Actions**: turn on email for failed
   workflows.
5. Open **Actions > Retention cleanup > Run workflow**. It should print "Finished."
6. Test the email once: set a wrong key of the same length in GitHub, run the job, and wait
   for the email. Then set the right key and run it again.

If the job fails, open its log. "Partly done" means that Slack could not be asked about
someone. If that repeats, ask them to disconnect Slack, or run `delete_slack_data`.

**Once a month,** check that the job's last run is green and less than 8 days old. GitHub
turns schedules off after 60 days without activity in the repository, and sends no failure
email for that. If it is off, choose **Enable workflow** and run it.

To replace the key, change it in Railway, wait for the deploy, then change it in GitHub.

**By hand.** Sign-in starts clean up old records automatically. To clean up everything
now, run `python -m flowpilot_api.purge_expired` in a shell inside the running
container (`railway ssh`). The same command deletes write-limit counters
whose day window started more than 2 days ago and, if it deleted any, prints
"Deleted N write-limit record(s)." Nothing else removes those counters
([0077](implementation/0077-write-rate-limits.md)).

**If Slack import is on, run this command at least every two weeks.** It asks Slack
whether each person still allows FlowPilot, and deletes the imported messages of anyone
who removed it. Slack requires that within 14 business days. The weekly job does this
for you once it is set up. If it prints "Could not check N Slack connection(s)", run it again
later. Before you turn Slack import off, ask everyone to disconnect it, or run
`delete_slack_data` for them ([0118](implementation/0118-slack-import.md)).

If Gmail import is on, run this command at least once a month. It deletes
imported emails that are older than 90 days and that no task uses, and prints
"Deleted N imported Gmail source(s) and M Gmail import record(s)." Otherwise
that happens only when the person next imports
([0113](implementation/0113-gmail-import.md)). With Google Calendar import on, it also
deletes year-old records of imported events that were deleted from FlowPilot.

### Replace the token encryption key

Do this if the key may have been exposed, or when someone who could read it leaves
([0115](implementation/0115-key-rotation.md)). `FLOWPILOT_TOKEN_KEYS` is a list such as
`k1:…`. The first key seals new tokens, and every key in the list can open old ones.
Set it in Railway's **Variables** page, never in chat, a file or a command.

1. Make a new key with an ID you haven't used, here `k2`, and save it in your password
   manager:
   ```
   python -c "import secrets; print('k2:' + secrets.token_urlsafe(32))"
   ```
2. Put the new key **last**: `k1:…,k2:…`. Deploy, and wait until the previous
   deployment is removed.
3. Put the new key **first**: `k2:…,k1:…`. Deploy, and wait again.
4. Open a shell inside the running container (`railway ssh`) and run:
   ```
   python -m flowpilot_api.reseal_tokens
   ```
   Expect `You can remove: k1.` If it says to run it again, do so. If it says a token
   could not be opened, keep every key and find the one that is missing.
5. Remove the old key: `k2:…`. Deploy, then run the command once more. Expect
   `No other key is configured.`

From step 3 on, don't roll back to a deployment from before step 2: it can't open tokens
sealed with the new key, and new connections use that key as soon as step 3 is live.
Otherwise go back one step at a time. After a rollback to step 2, new tokens are sealed
with the old key again, so repeat from step 3 before removing it.

If both the key and a copy of the database may have leaked, also ask people to disconnect
and connect again.

### Read feedback

FlowPilot sends no email or alert for new feedback, so check it regularly.
Open a shell inside the running container (`railway ssh`) and run:

```
python -m flowpilot_api.list_feedback --limit 50
```

Add `--since YYYY-MM-DD` (UTC) to see only newer messages. Each line is one
JSON object with the time, the sender's subject, the type, the screen if they
included it, and the message. Non-ASCII characters are printed as `\uXXXX`
escapes. The output is personal data: don't paste it into issues or pull
requests.

### Remove a person

1. **Auth0:** open the user, then choose **Block**.
2. **Railway:** open a shell inside the running FlowPilot container
   (`railway ssh`) and run:
   ```
   python -m flowpilot_api.revoke_sessions --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Revoked N session(s).`
3. **Each shared workspace:** go to **Workspace access**, then **Members**,
   then **Remove access**.

To delete a person's account data:

1. The person downloads their data, leaves each shared workspace, and deletes
   any workspace where they are the only member. The only owner of a shared
   workspace must make someone else an owner before leaving.
2. Block or delete them in Auth0.
3. Run the `revoke_sessions` command above.
4. Delete their feedback in the same shell:
   ```
   python -m flowpilot_api.delete_feedback --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N feedback message(s).`
5. Delete their AI suggestion consent and usage records in the same shell
   (needed even if the feature is now off):
   ```
   python -m flowpilot_api.delete_ai_data --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N AI consent(s) and M AI usage record(s).`
6. Delete their Gmail connection in the same shell (needed even if Gmail is now
   off). When Gmail is configured, this also asks Google to remove FlowPilot's
   access:
   ```
   python -m flowpilot_api.delete_gmail_data --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N Gmail connection(s), M pending connection(s), K connection
   event(s) and I imported-email record(s).`, then `Deleted N imported email(s) that
   no task uses and kept M.` Step 1 deletes emails in workspaces only they belong to.
   A kept email is one a task uses, one whose reply is still saving or uncertain, or one in a
   workspace they can no longer write in. If it says that some emails may remain, run the
   command again.
7. Do the same for Google Calendar:
   ```
   python -m flowpilot_api.delete_calendar_data --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N Google Calendar connection(s), M pending connection(s), K
   connection event(s) and I imported-event record(s).` Events already imported are
   work items in their workspaces, which step 1 deletes.
8. Do the same for Slack. This also deletes their imported messages:
   ```
   python -m flowpilot_api.delete_slack_data --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N Slack connection(s), M pending connection(s), K connection
   event(s) and I imported-message record(s).`
9. Do the same for Gmail drafts. This also deletes their reply drafts in FlowPilot;
   drafts already saved stay in their Gmail:
   ```
   python -m flowpilot_api.delete_gmail_draft_data --subject 'auth0|<user id from Auth0>'
   ```
   Expect `Deleted N Gmail drafts connection(s), M pending connection(s), K
   connection event(s) and I reply draft record(s).`
10. Delete the name they chose for shared workspaces:
    ```
    python -m flowpilot_api.delete_name --subject 'auth0|<user id from Auth0>'
    ```
    Expect `Deleted N name(s).`

Their FlowPilot user ID remains, because shared items still point to it.

Removing someone keeps their private data. Ask them to use **Leave
workspace…** first if they want it deleted.
