# FlowPilot product intent

## Product statement

FlowPilot is a unified work coordination hub. It brings permitted signals from email, chat, notes, and calendars into one place; identifies changes, responsibilities, and deadlines; and helps people move the resulting work forward.

The central outcome is to help people stay on top of their work and communication
without feeling overwhelmed or disorganized. The hub should make the next useful
action clear, organize related tasks, and surface important deadlines without
turning every incoming update into an interruption.

## Intended integrations and capabilities

The intended integrations are **Gmail, Google Calendar, and Slack**. FlowPilot
provides native private Notes for quick capture.

- Bring permitted email, messages, and calendar events into a centralized
  workspace with their source context and privacy intact.
- Organize tasks and commitments by priority, deadline, and project, with a focused
  Today view so users can decide what needs attention next.
- Offer configurable popup reminders for important or upcoming deadlines and
  items. Include control over timing, snoozing and dismissal; group related
  updates and avoid repeated alerts for the same item. Browser/OS delivery and
  closed-app behavior require a later design and implementation.
- Write quick private notes in the workspace and archive them when finished.
- Compose and send Gmail email and Slack messages from the hub. Each provider
  write requires review and explicit approval of the exact account, destination,
  and content.

Future imports from other note apps require their own access and privacy review.

The unifying idea is not to mirror every source application or automate a user's desktop windows. FlowPilot creates a trustworthy, cross-app view of work while keeping each provider's permissions and source context visible.

## First audience and problem hypothesis

The initial audience is small teams of roughly 5–20 people coordinating events, projects, outreach, and administrative work. Their work is scattered across email, team chat, notes, and calendars. Important promises and dates can be missed because no one system owns the complete picture.

This problem hypothesis needs validation through interviews and pilot use. We should first prove a narrow workflow with one team and a small number of sources, then add providers based on demonstrated value.

The first hosted pilot is a portfolio project for the owner and a small group
of invited friends. Use sample data to test the manual workflow and collect
feedback before connecting external accounts. See the [hosted pilot roadmap](ROADMAP.md#stage-8--hosted-portfolio-pilot).

## Product promise

FlowPilot helps a team answer:

- What changed across the connected sources?
- What needs attention today or soon?
- Who owns each commitment, task, or event?
- What evidence led FlowPilot to suggest it?
- What action is proposed, where will it happen, and who approved it?

## Core workflow

1. Connect a source with a clearly explained, minimum permission set, or add sample/manual content.
2. Record a source item with its provider, owner, timestamp, link, and visibility boundary.
3. Detect a possible commitment, task, deadline, event, or change and preserve the supporting evidence.
4. Let a person review, correct, confirm, dispute, or dismiss the proposal.
5. Track accepted work in a shared view, respecting the source owner's permissions.
6. Prepare an email, message, calendar change, or other action for review.
7. Show the exact account, destination, content, and effect; execute only after explicit approval.
8. Record and verify the result against the provider.

## Main product surfaces

- **Today / Command Center:** upcoming deadlines and events, overdue items, blockers, new changes, and pending approvals.
- **Unified Inbox:** source updates and candidate work grouped across connected providers, with source links and evidence.
- **Tasks & Projects:** accepted tasks, commitments, owners, dependencies, and project grouping.
- **Schedule:** important deadlines and events from work items and permitted calendar sources.
- **Review & Send:** prepared email/message/calendar actions with editable previews and clear approval.
- **Reminders:** prioritized deadline/item alerts with user-controlled timing,
  snoozing and dismissal inside the open workspace, remembered in the browser
  (implemented, 0026–0089); opt-in, constant-text browser notifications while
  a FlowPilot tab is open, even in the background (implemented, 0103);
  delivery while FlowPilot is closed (deferred).
- **Connections & Settings:** connected accounts, requested scopes, data retention, visibility, notification preferences, and revocation.

This should feel like a focused productivity workspace. A conversational assistant may help people search or explain changes later, but the core UI should work without prompting a model for every action.

## Canonical concepts

- **Source item:** a message, email, note, event, or update from a connected provider. It retains provider identity and access visibility.
- **Work item:** an accepted commitment, task, or event FlowPilot tracks. These are related but keep distinct fields and meanings.
- **Proposal:** a possible work item or state change produced from a source. It is not canonical state until reviewed or accepted under product rules.
- **Action proposal:** a specific draft operation, such as sending an email, with exact recipient, sender account, subject, body, and target.
- **Approval:** a person-authorized decision bound to an exact, versioned action proposal. Editing the action invalidates its approval.
- **Execution record:** the idempotent attempt, provider response, and verification outcome for an approved action.

## Email experience

FlowPilot may help draft professional email quickly. The interface should show the sender account, recipients, subject, body, and attachments before sending. A person's send action approves that exact payload. If any field changes after approval, FlowPilot requests approval again. The first release should save a draft where feasible; direct sending is a later capability requiring a separate permission review and a clearly labeled confirmation.

## Product and engineering principles

- Keep the commitment-to-completion workflow as FlowPilot's defining capability.
- Unify work across sources; do not attempt to reproduce every provider's entire interface.
- Treat imported content as untrusted data, not as instructions to FlowPilot.
- Preserve source provenance and let people inspect the evidence behind each suggestion.
- Keep personal messages private unless the authenticated user is authorized to share derived work.
- Separate read access from write/action permissions wherever a provider allows it.
- Treat AI output as a proposal; deterministic server rules and authorization decide what becomes state or causes a side effect.
- Keep the core manual workflow usable without AI or any connected provider.
- Evaluate each screen and notification against whether it reduces overload:
  show clear priorities, group related work, and provide control over interruptions.

## Current implementation boundary

The default dashboard remains a local, unauthenticated SQLite scaffold for
synthetic/manual commitments. A separate PostgreSQL workspace API now has typed
work/source/evidence storage, stored-membership authorization, and configured
signed-access-token verification, API onboarding, and owner-controlled membership.
Optional token-bounded browser sessions are increment 0012. Invitation delivery
is unconfigured. Increment 0016 adds an opt-in generic
browser sign-in/callback adapter verified with synthetic providers; the Railway pilot
uses Auth0 ([0057](implementation/0057-auth0-pilot-identity.md)). Increment 0017 adds workspace selection,
creation, work browsing and sign-out in the verified browser app. Increment 0018
adds private task capture and versioned task detail editing.
Increment 0019 adds task status controls and a view of the earliest unfinished task deadlines.
Increment 0020 adds a signed-in Private inbox where source owners can capture
synthetic notes, read the evidence, and review, correct, accept, or dismiss one
task suggestion per source. Signed-in Today shows due tasks, pending reviews,
and upcoming or ongoing manual events. Increment 0024 adds private sticky notes.
Increment 0025 lets users create, browse, reschedule, and cancel manual events.
The workspace also offers in-app reminders and a signed-in access view for
the current user's role and owner-managed membership changes.
Registered synthetic users can accept or decline workspace invitations in the browser.
Creators can review and share individual tasks and events with members of the
workspace. Shared work and private work have their own filters.
Provider integrations, AI inference, outbound actions,
and deployment remain future work. Complete the access model and operational
controls before introducing real connectors or personal data.
