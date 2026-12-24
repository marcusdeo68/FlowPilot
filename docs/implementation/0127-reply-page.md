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

## How it looks

The page follows the strip board of [0135](0135-strip-board.md). The reply is a letter on the
same sheet as the email it answers: account, recipient and subject are its head, the text
follows without a gap, and the length and **Save text** are its foot. On screens from 1216 px
the email stays on the left while the reply is written on the right; below that they stack.
What the reply is waiting for stands in a strip under the letter: orange for a decision,
green when saved, red when an attempt failed, always with the words.

**One button is filled: the step most people take next.** `nextStep` in `workspace-reply.js`
picks it from the reply's state. It only changes how a button looks; what a button may do is
decided where it was before.

| The reply | Filled |
| --- | --- |
| Not started, Gmail drafts connected | Prepare reply |
| Empty, or with unsaved text | Save text |
| Text saved | Approve reply |
| Approved, connection active | Save as Gmail draft |
| Uncertain | Check Gmail |
| Still saving, or could not be read | Check again |
| Two different texts, or saved | None in the reply |
| A question whether to delete | Delete reply, in red |

An open email can also hold a task suggestion. **Accept and create task** is filled until the
person starts the reply, because the suggestion is already there to decide on. From
**Prepare reply** until the draft is saved, the reply's step is filled instead: someone who
started a letter is most likely to finish it.

**Turn on AI replies** and **Write with AI** are never filled, because sending the email to
the AI is an offer and not the expected step. Everything that sends or saves outside
FlowPilot is a boxed button with its full name. Underlined words are kept for deleting
(which asks first), disconnecting and turning AI replies off.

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
  `aria-disabled`, so a screen reader says so). The second starts when the result is on
  screen, and a press is judged by when it was made, so a slow device cannot use the pause
  up or deliver a click after it. Repeats of a held key are ignored wherever the keyboard
  is by then. Counting clicks is not enough, because the browser starts a new count when
  the button under the mouse changes.
- **A mouse that has not moved has not chosen anything new.** The page remembers where the
  mouse was when it started a step (`aim`). Until it moves, its presses are ignored
  everywhere during the pause, and after the pause too if the page scrolled, because it
  may then be on another section's button. Moving the mouse, turning its wheel, pressing a
  key, or changing email, view or workspace forgets it. A finger is only held back by the
  pause. Screen reader and keyboard clicks are not affected.
- **The button just used stays in place, dimmed.** Approve remains beside Save. It is
  `aria-disabled` and not `disabled`: Chromium does not tell the page about a mouse press on
  a disabled button, so that press would take the focus off the state text.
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
two seconds, and count the requests that were sent. The gaps are set in the events' own
times, so they are exact on a slow computer too. Tests that are not about gestures or
timing use a pause of 50 ms, set by the test and not by the page.

Three tests cover the look: the filled button in every state of the table except **Check
again**, that what leaves FlowPilot is never an underlined word, and the layout at six widths
from 320 to 1440 px.

## Limitations

- Never used with real Gmail or a real model.
- The owner has not approved the Gmail drafts connection notice, so hosted mode
  refuses to start with the feature on ([0129](0129-drafts-startup-guards.md)).
- A failed save does not say why; the server keeps the reason but does not return it.
- Unsaved text is kept in this tab only and is lost on a reload the person confirms.
- For about a second after each step the reply's buttons do nothing. If the page scrolled,
  the mouse must also move a little before it can click again at the same place.
- When someone chooses to leave for the provider with unsaved text and its page is slow, the
  connect button works again after a second. The browser does not say which answer was
  given, so the page cannot tell staying from a slow departure. Pressing it again only
  starts connecting again.
- Someone with no workspace open does not see **Turn off AI replies**.

## Next

A live check with a test Gmail account, after the notice is approved.
