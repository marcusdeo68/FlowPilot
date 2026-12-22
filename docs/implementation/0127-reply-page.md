# 0127 - A page for replies

## What changed

An email imported from Gmail now has a **Reply** section in Private inbox, for the server
work of [0121a](0121a-gmail-reply-drafts.md), [0121b](0121b-ai-reply-drafts.md) and
[0122](0122-reply-draft-safety.md). A person prepares a reply, writes it (or lets the AI
write the first text), approves it, and saves it as a draft in Gmail. A **Gmail drafts**
panel connects and disconnects the separate Google permission. The page always says that
FlowPilot never sends email.

Everything stays hidden while `FLOWPILOT_GMAIL_DRAFTS` is off, and **Write with AI** while
`FLOWPILOT_AI_REPLIES` is off. Both are off. No API, migration or permission changed; the
only server change serves the new script.

## Request path

1. The Gmail drafts connection is read after sign-in. A 404 means the feature is off.
2. Opening an imported email reads its reply. With the feature on, 404 means "no reply yet".
3. Each button sends one request. The answer is the whole reply, and the page shows that.
4. After a refusal, an outage or a lost answer, the page reads the reply again and shows
   its true state. If the lost request had worked, it says so.

## Why it is built this way

- **Approval covers what is on screen.** Approve and Save send the version and hash of the
  reply being shown, taken at the click, and both are off while the text differs from the
  saved text. A change made in another tab is shown before it can be approved.
- **Typed text is never replaced.** If the saved reply changed elsewhere, both texts are
  shown and the person picks one. Text left unsaved in one email comes back when it is
  reopened. Leaving the page or signing out asks first. An expired session clears the text,
  because the next person at the computer must not see it, and says so.
- **Request IDs outlive a lost answer, but not a decision.** Saving again after a lost
  answer sends the same ID, so the server answers with what happened. Once a save is known
  to be saved, failed or uncertain its ID is dropped: approving the same text again keeps
  the version, and the old ID would return the old outcome without saving.
- **One gesture takes one step.** Approving, saving, agreeing to the AI notice and sending
  the email to the AI are separate decisions. After each step the keyboard moves to the
  state text, never to the next button, and the buttons rest for one second (marked
  `aria-disabled`, so a screen reader says so). Repeats of a held key are ignored wherever
  the keyboard is by then. So is a second click at the same spot, in any section: the page
  can scroll another button under a mouse that has not moved. Counting clicks is not
  enough, because the browser starts a new count when the button under the mouse changes.
  Approve also stays in place, disabled, when Save appears beside it.
- **Turning AI replies off never needs a reply.** The setting belongs to the person, and the
  server lets any signed-in person withdraw it. The switch has its own section in Private
  inbox, for every role, whenever AI replies are available and the setting can be read.
- **Hidden parts are emptied.** Signing out or switching workspace clears the account,
  recipient, subject and text from the page, not only from view.
- **A 200 is not "saved".** The page reads the reply's `state`.
- **Check Gmail comes before Delete** for an uncertain reply, and both wait until Google can
  no longer be finishing the request.
- **Its own request function.** The shared one hides response headers, and this page needs
  `Retry-After` and must tell a proxy's error page from FlowPilot's answer.

## Example

Sam approves a reply and saves it; the connection drops. The page reads the reply, finds
it saved, and shows "Saved as a draft in Gmail. Nothing was sent." If that read had failed
too, **Save as Gmail draft** would stay, and choosing it again could not make a second one.

## Validation

`tests/test_reply_browser.py` runs Chromium against PostgreSQL with a fake Google and a fake
model. It covers the whole path by keyboard, changes in another tab, expired approvals, lost
and late answers, every failure while preparing and saving text, uncertain saves, unsaved
text, deletion, AI consent and limits, and phones in light and dark with axe. Gestures use
a real mouse with gaps of 100 to 800 ms, a native double-click, and Enter and Space held for
two seconds, and count the requests that were sent.

## Limitations

- Never used with real Gmail or a real model.
- The owner has not approved the Gmail drafts connection notice, so hosted mode
  refuses to start with the feature on ([0129](0129-drafts-startup-guards.md)).
- A failed save does not say why; the server keeps the reason but does not return it.
- Unsaved text is kept in this tab only and is lost on a reload the person confirms.
- For about a second after each step the reply's buttons do nothing. A second click on the
  now disabled Approve button also takes the keyboard focus off the state text.
- Someone with no workspace open does not see **Turn off AI replies**.

## Next

A live check with a test Gmail account, after the notice is approved.
