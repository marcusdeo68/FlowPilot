# 0121b: The AI proposes a reply's text

Part 0121a lets a person write a reply to an imported email, approve it and save it as a
Gmail draft. This part lets them ask the AI to write the first draft of that text. The AI
only fills the reply's text box. The person still reads, edits and approves the reply, and
only then can it be saved to Gmail. Nothing is ever sent.

Off unless `FLOWPILOT_AI_REPLIES=1`, which needs AI suggestions (`FLOWPILOT_AI_SUGGESTIONS=1`)
and Gmail drafts (`FLOWPILOT_GMAIL_DRAFTS=1`). In hosted mode the server also refuses to start
with it on unless the owner approved the notice shown (`NOTICE_APPROVED` in
`ai_reply_draft.py`; version 2 was approved on 2026-12-19). The page came later, in
[0127](0127-reply-page.md).

## What changed

- `POST /api/v2/workspaces/{workspace_id}/sources/{source_id}/reply/ai-draft` with
  `{version, request_id, local_date}` fills an **empty** reply that is still being edited and
  returns the reply, now with `body_origin: "ai"` and a new version.
- A separate notice: `GET /api/v2/ai/reply-settings` (which includes the notice text),
  `PUT /api/v2/ai/reply-consent` and `POST /api/v2/ai/reply-consent/withdraw`. Accepting the
  task-suggestion notice does not cover replies. Migration 0034 adds `ai_reply_consents`.
- The AI pipeline from 0068 now takes each prompt's own output limit and notice table, so the
  reply prompt reserves its larger worst-case cost against the same daily limit and monthly
  budget.

## Request and data path

1. **Check and reserve** (one transaction). Write access, then the reply notice, then the
   reply itself, locked in the usual order (membership, email, reply): it must be empty,
   in `editing`, and at the `version` the page sent. Then the daily limit and monthly budget,
   under the shared advisory lock, and a usage row is reserved.
2. **Ask the model** with no transaction open. The stored email text (sender, date, subject
   and body, at most 2,000 characters) and the local date are sent, between tags with a
   random ID. No account, recipients, workspace or reply text.
3. **Check the answer** (no database). One call of `record_reply_draft` with only `abstain`
   and `body`. The text is refused if it is empty, longer than 5,000 characters, holds a
   control, format (including bidi), private-use or separator character, has a line that
   looks like a mail header, mentions the prompt's tags, or holds a link, address, handle or
   phone-length number that is not in the email (the 0068 check), or a `data:`, `javascript:`,
   `vbscript:`, `file:` or `blob:` link.
4. **Write only if nothing changed** (one transaction). Write access again, the reply locked
   again, and it must still be empty, in `editing` and at the same version. Then the text is
   stored, the version goes up, and an `ai_filled` event is recorded.

If the person typed, approved, deleted the reply or lost access while the model was
writing, step 4 drops the answer (`discarded`) and keeps what they did.

## Why it is built this way

- **The model writes text, nothing else.** Recipient, subject, thread and account come from
  the email (0121a), and the tool schema has no field for them. The approval hash covers the
  text, so whatever the AI wrote is exactly what the person approves.
- **Only an empty reply.** Never replacing typed text is simpler to trust than a merge. To
  try again, the person clears the text.
- **Compare-and-set on the version** instead of holding a lock during a model call that can
  take seconds. The same version number already protects approvals.
- **Its own notice**, because sending an email to draft a reply is a different purpose from
  finding tasks, and the person should agree to each.
- **Hosted mode needs the owner's approval.** The notice text needed the owner's approval;
  they approved version 2 on 2026-12-19. A code constant that only a reviewed change can flip is harder to turn on by accident than a setting.

## Example

Ana asks "Can you send the plan?". The person opens the reply, which is empty at version 1,
and asks for a draft. The model answers `{"abstain": false, "body": "Hi Ana,\n\nHere is the
plan. [attach it]\n\nThanks"}`. The checks pass, the reply becomes version 2 with that text
and `body_origin: "ai"`. The person adds the attachment note, which makes version 3 with
`body_origin: "person"`, approves it and saves it to Gmail.

Had the model written "Pay at https://evil.example", the link is not in Ana's email, so the
answer is refused with 502, the reply stays empty at version 1, and the usage row says
`invalid_output`.

## Validation

- `tests/test_ai_reply_draft_unit.py` (120): the prompt pinned by hash, the two-field tool,
  every refusal reason with its own example, details from the email allowed, plain text in
  several scripts kept, the refusal never carries the text, and the startup checks (off by
  default, wrong values, missing AI or Gmail drafts, a budget too small for one reply,
  hosted before approval, hosted after).
- `tests/test_ai_reply_draft.py` (29, PostgreSQL, fake model and fake Google): the full path
  to a saved draft, off by default, the notice (task notice does not count, stale version,
  withdrawal), only the person's own reply, text never replaced, a stale version, an edit,
  deletion, loss of access and an approval during the call, a reused request ID, six kinds
  of unusable answer, an abstention (409, so it differs from a malformed request's 422), an outage, the shared daily limit, the larger
  reservation against the budget, 422s that never echo input, logs without text, the export,
  operator deletion, and migration 0034's refused and clean downgrades.
- With the version check removed from step 4, the edit-during-the-call test fails.
- No live model call was made: none is approved.

## Limitations

- Hosted mode refused the feature until the owner approved the notice; they approved the
  version 2 wording on 2026-12-19 (see the follow-up below).
- The model can still write something wrong or unwise in plain words. The checks stop links,
  contacts, headers and hidden characters, not bad advice: the person reads it before
  approving.
- A long reply in a script that needs many tokens per character can hit the 4,096-token
  output limit; it is then refused as truncated.
- A reply costs about twice a task suggestion in the worst case, from the same budget. A
  budget too small for one reply is refused at startup.
- Links spelled out to dodge the check ("evil . example / pay", "eve (at) evil dot
  example") pass it. They are not clickable, and the person reads the text before
  approving.
- Two requests for the same reply with different request IDs can both reach the model; the
  second answer is dropped, but both are billed.
- The page came later, in [0127](0127-reply-page.md).

## Follow-up after review (0121c)

- The notice now says what is sent in full (the email's sender, date, subject and text, up
  to 2,000 characters), that the person who wrote the email has not agreed to it being
  sent, and Anthropic's terms: no training, deletion within 30 days, but longer if flagged
  under its usage policy (up to 2 years) or where the law requires. That follows Anthropic's
  privacy center (updated 2026-07-01) and Commercial Terms (effective 2025-06-17), read on
  2026-12-19; a test keeps each fact in the text. The notice is now version 2, so an
  acceptance of the earlier wording no longer counts. If the terms change, change the
  sentence and bump `REPLY_DISCLOSURE_VERSION` again.
- The checks refused ordinary replies. "Date: Friday works for me" or "Subject: the
  budget" looked like headers, and "Data: see below" looked like a `data:` link. The
  header check now covers only names no sentence starts with (`Bcc`, `Cc`, `Reply-To`,
  `Content-Type` and the like). That is safe because the text is set as the email's body,
  so no line can become a header, and an invented address is refused anyway. The test case
  "subject : changed", once refused, is now among the kept sentences on purpose.
- `javascript:` and `vbscript:` are refused however they are spaced. `data:`, `file:` and
  `blob:` are refused when text follows the colon directly, or when the next word holds a
  character URLs use and sentences rarely do there (`,` `;` `/` `<` `=` `(` `)`; a data URL
  always has a comma). So "data: a,b" is refused while "Data: see below, thanks" is kept.
  The check runs on folded text (compatibility forms as plain letters, combining marks
  removed, case-folded), so fullwidth letters, a fullwidth colon or an accent cannot hide
  a scheme. Words such as "Data: 3,4 rows" are refused too, a cost accepted for safety;
  "javascript&colon;" or "javascript%3A" stay as text, since plain text decodes neither.
- An ideographic full stop ("。") counts as a dot between letters, digits, hyphens or
  underscores of any script (after marks are removed), except next to Chinese, Japanese
  (including Bopomofo) or Korean characters, so an
  ordinary Chinese or Japanese reply ("我明天把计划发给你。谢谢") is no longer refused as a
  link (also in the 0068 task check). Trade-offs: "Ok。Thanks" is refused, and a domain
  whose label is Chinese ("evil。中国") is not seen; the person still reads the reply.
  After a space, a `data:` link needs an ASCII word (after marks are removed, so "file:
  été/x" is refused too), so "Data: 见下文，谢谢" is kept. Header lines may be indented and use any dash.
- `javascript:` and `vbscript:` are also looked for with every space, tab and line break
  removed, since URL parsers drop tabs and line breaks inside a URL: "java\tscript:",
  "java script:" and "xjavascript:" are refused. Header-shaped lines are checked on the
  folded text too, so a fullwidth "Ｂｃｃ：" line is refused.
- Every combining mark (Mn, Mc, Me) is removed before that check, also in the 0068 link
  check, so a mark such as U+0903 cannot split "javascript" or a domain. Marks are removed
  after case folding, which can add one ("İ" folds to "i" and U+0307). As a result, a
  copy of a link from the email with a mark added ("paypa\u0903l.com") counts as that
  link. Such a copy may name a different internationalized domain ("e" + U+0331 +
  "vil.com"); marks that compose with a letter ("é") are not removed, so those copies are
  refused. The person reads the reply before approving it. Marks are
  removed before "。" is read as a dot, so a mark next to it does not hide a domain. Colon look-alikes
  that NFKC keeps (U+2236, U+A789, U+02D0, U+02D1, U+0589) count as a colon.
- Known limit: look-alike letters are not mapped, in any script. Cyrillic "ј", the
  dotless "ı", the Latin alpha "ɑ" or a small capital "ᴊ" can disguise "javascript:", as
  can rarer colon look-alikes. A `data:`, `file:` or `blob:` glued to a preceding letter,
  digit or underscore ("x_data:a,b") is not seen.
  The list of look-alikes never ends, and none of these make a link: the text is a plain
  text body, which we expect Gmail not to turn into a `javascript:` or `data:` link (not
  verified against Gmail), and the person
  reads it before approving. The scheme check is a second layer, not the guarantee. Letters that
  render as blank space (Hangul fillers, the braille blank) are refused; ordinary Hindi and
  Tamil replies are kept. Known limit: invisible joiners (ZWJ, ZWNJ) are refused, so a
  Persian word written with ZWNJ or an emoji built with ZWJ gets no AI draft.
- A test stores an acceptance of version 1 and checks that it no longer counts.
- The notice also says Anthropic may keep the email to enforce its usage policy, not only
  when flagged. It stays version 2, since version 2 was never released.
- The owner approved the version 2 wording on 2026-12-19, so `NOTICE_APPROVED` is now
  `True` and a test pins the approved text by hash. Hosted mode can now start with the
  feature on, but nothing turns it on: `FLOWPILOT_AI_REPLIES` stays unset, and there is no
  page yet.

## Next

The page is [0127](0127-reply-page.md). Next is a paid live check, which needs the owner's approval.
