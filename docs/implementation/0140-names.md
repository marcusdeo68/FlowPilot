# 0140 - Names in shared workspaces: server

## What changed

A person can choose a name, and people in the workspaces they share can read it. Until now
an owner saw only ID codes, and members and observers had no list of people at all. This is
the server part. The page does not use it yet, so nobody sees a difference.

- `GET` and `POST /api/v2/me` also return `display_name`, which is `null` until it is set.
- `PUT /api/v2/me/name` sets the caller's own name, or clears it with `{"name": null}`.
- `GET /api/v2/workspaces/{id}/people` lists the active members' user IDs and names, for any
  active member, observers included.
- The person's own name is in their export. Other people's names are not.
- `python -m flowpilot_api.delete_name --subject …` clears a name when an account is removed.

**New for members and observers:** they can now read who is in the workspace. The members
list, with roles, stays owner-only.

## Request and data path

`PUT /me/name` passes the usual checks (write scope, plus Origin and CSRF for a cookie), then
`clean_display_name`, then updates `users.display_name` for the verified issuer and subject.
No user ID is accepted from the client. Someone who is not registered gets 404.

`GET …/people` first checks the caller's stored membership, then reads names in one query
that requires `m.active`. That query is the only place that returns other people's names.

| Situation | Name visible? |
| --- | --- |
| Both are active members now | Yes, in every role |
| Invitation pending, declined or revoked, either direction | No |
| Left, or access removed | No, not even to the owner |
| The two share only a different workspace | Not in this one |

## Why it is built this way

- **Typed by the person, not taken from Auth0 or email.** FlowPilot stores only what someone
  chose to write, and they can clear it. No sign-in scope changes.
- **One endpoint for names.** Members, history, invitation and work responses are unchanged,
  so there is one rule to check instead of one in each response.
- **No name history** ([decision 0070](../DECISIONS.md)). Old names would outlive the choice to
  remove them. History rows keep recording user IDs.
- **Names prove nothing.** They are not unique and not checked. The page must show an ID code
  beside each name, and the server still acts only on full IDs.
- **A refused name is never repeated.** The app's default validation error returns the
  caller's input, so this route has its own class that answers with one fixed text, as
  feedback and notes do.

### What a name may be

Refusing someone's real name is worse than allowing an odd one, so the rule refuses only what
could mislead: control characters, direction overrides, blank-looking letters, `@`, `:`,
brackets, markup, symbols and emoji, more than eight accents on one letter, and a run of eight
or more hex characters with a digit, which looks like an ID code. A name needs at least one
letter or digit and at most 100 characters. A few emoji-like punctuation marks, such as `‼`,
count as punctuation and are allowed.

**Invisible characters** are refused, except these, which real names are spelled with:

| Kept | Where | Why |
| --- | --- | --- |
| Zero-width joiner and non-joiner | Inside a word; a run is reduced to one | Persian, Kurdish, Sinhala |
| Kanji variant selectors (U+FE00 to FE02, U+E0100 to E01EF) | One, right after a kanji | They pick the registered form of a name such as `辻󠄀` |
| Mongolian selectors and vowel separator (U+180B to 180F) | Right after a Mongolian letter | They pick the letter's form |
| U+FE00 | One, right after a Myanmar or Phags-pa letter | Dotted letters of Khamti and Aiton |

Direction marks, and joiners at the ends of a word, are dropped. So two names can still differ
only in something nobody can see, just as two people can have the same name. That is why the
ID code is always shown.

The first draft of the rule was tried on 33 names from many languages. It refused 17 and
changed the spelling of 3, so it was loosened:

| First draft | Problem | Now |
| --- | --- | --- |
| Store the NFKC form | Takes the Thai and Lao vowel AM apart (`น้ำ`) | Store NFC; use NFKC only to look for hidden `@` and ID codes |
| Punctuation `. ' ’ - ,` only | Refused Tibetan, Amharic, Hebrew, Japanese, Hindi initials, `a/l`, `s/o`, `N!ani` and typed Hawaiian okinas | Any script's punctuation except brackets; in ASCII ``. , ' " ` - / !`` |
| Joiners only between letters | Refused Kurdish and Mongolian spellings | One allowed inside a word, dropped at its ends |
| Refuse direction marks | Some right-to-left keyboards add them | Dropped. Overrides are still refused |
| Four accents in a row | Burmese `လျှော့` has five | Eight |
| 50 characters | Full Sri Lankan and South Indian names are longer | 100 |

Look-alike letters from other alphabets are allowed, and so is `example.com`, because dots
belong in names. The page must show a name as plain text, never as a link.

## Example

Ana sends `PUT /api/v2/me/name` with `{"name": "Ana"}`. Ben, an observer in the same
workspace, now gets `{"user_id": "3f2a91c4-…", "display_name": "Ana"}` from `/people`. The
owner removes Ana's access, and the next `/people` answer has no row for her, for the owner
too. Ana still sees her own name in `/me` and can clear it.

## Migration order

`0037_display_names` follows `0035_ai_usage_candidates`. **The unmerged branch
`0036b-title-search` has `0036_title_trgm` on the same parent.** Whichever merges second must
be re-pointed at the other: change its `down_revision`, `SCHEMA_REVISION` and the six tests
that pin the revision. **Never put a revision underneath one that is already deployed.** The
live database would skip it, and `/readyz` would still pass. A new test needs no database and
fails while there are two heads.

The migration adds one nullable column and a check, so existing accounts start without a
name. The downgrade refuses while any name exists.

## Privacy notice: proposed words, NOT YET APPROVED

The owner has not approved this text. The published notice, its copy in
[PILOT_CHECKLIST](../PILOT_CHECKLIST.md) and Help are unchanged. It describes the page that
comes next, so it must be approved and sent before that page is deployed.

**What FlowPilot stores.** After "…and your workspace memberships and invitations.", add:

> If you add your name under **Invitations**, FlowPilot keeps it until you change or clear
> it, or your account is removed. It can be any name you like. FlowPilot does not take it
> from Auth0.

**Who can see it.** Replace the paragraph with:

> **Who can see it.** People who are in a shared workspace with you can see your name, if you
> added one, and your FlowPilot user ID. People you have only exchanged an invitation with
> cannot see your name. If you leave or are removed, people there no longer see your name,
> only your user ID beside things you did. FlowPilot does not check names. I run the database
> and can technically read it, so please don't add anything sensitive.

**Your controls.** Add after the list:

> Under **Invitations**, you can change or clear your name at any time. FlowPilot does not
> keep your earlier names.

**Help.** Replace the end of the paragraph, from "end your sessions", with:

> end your sessions, and delete your name, any feedback you sent, and your AI suggestion
> settings and usage records. Your account record and random user ID remain, attached to the
> shared items you added.

"No FlowPilot name or account ID is sent" to Anthropic stays true.

## Validation

The 158 tests in `tests/test_display_names.py` pass, 19 of them against PostgreSQL. Two try
every invisible character and every symbol in Unicode against the rule. One reads
every GET route in the API schema that it can address as an owner, a member and an observer,
and fails if another person's name appears outside `/people`.

The tests were checked by breaking the code. Each change made these tests fail, and was undone:

| Change | Failing tests |
| --- | --- |
| Drop `m.active` from the names query | 2 (removed, left) |
| Do not check the reader's membership | 6 |
| Do not filter by workspace | 4 |
| Add the unmerged `0036_title_trgm` | the single-head test |

The PostgreSQL suites for membership, invitations, sessions, export, deletion, retention,
migrations and write limits pass locally, as do Ruff, Pyright and the build. Browser tests
were left to CI, because no page changed.

## Limitations

- There is no page yet, so a name can be set only through the API.
- `/people` returns at most 100 people, like the other lists, and has no paging.
- An owner who reactivates a removed person sees only the ID code.
- Clearing a name cannot recall what someone already read or copied.

## Next

The page (PR B), after the redesign: a form under **Invitations**, names with ID codes in
**Workspace access**, and Help. It should put each name in its own element with
`dir="auto"`, and the real ID code in another, labelled and isolated from the name, so a
right-to-left name cannot reorder it. Tall accents must not cover the next row.
