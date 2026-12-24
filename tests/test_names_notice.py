"""The names page says what the owner approved on 2026-12-22, word for word (0149)."""

import re
from html import unescape
from pathlib import Path

import flowpilot_api

ROOT = Path(__file__).resolve().parents[1]
PAGE = (Path(flowpilot_api.__file__).with_name("web") / "workspace.html").read_text("utf-8")
CHECKLIST = (ROOT / "docs" / "PILOT_CHECKLIST.md").read_text("utf-8")

# Do not edit these without the owner's approval.
STORED = (
    "If you add your name under Invitations, FlowPilot keeps it until you change or clear it, "
    "or your account is removed. It can be any name you like. FlowPilot does not take it from "
    "Auth0."
)
VISIBLE = (
    "People who are in a shared workspace with you can see your name, if you added one, and "
    "your FlowPilot user ID."
)
WHO = (
    f"Who can see it. {VISIBLE} People you have only exchanged an invitation with cannot see "
    "your name. If you leave or are removed, people there no longer see your name, only your "
    "user ID beside things you did. The workspace's owners also still see your user ID in the "
    "list of members, marked as inactive. FlowPilot does not check names. I run the database "
    "and can technically read it, so please don't add anything sensitive."
)
CONTROLS = (
    "Under Invitations, you can change or clear your name at any time. FlowPilot does not keep "
    "your earlier names."
)


def squash(text):
    return " ".join(unescape(text).split())


def test_the_name_form_carries_the_approved_notice():
    form = PAGE.split('<form id="name-form"', 1)[1].split("</form>", 1)[0]
    text = squash(re.sub(r"<[^>]+>", "", form))
    for paragraph in (STORED, WHO, CONTROLS):
        assert paragraph in text
    # The sentence that matters most is there without opening anything.
    outside = squash(re.sub(r"<[^>]+>", "", re.sub(r"<details.*?</details>", "", form, flags=re.S)))
    assert VISIBLE in outside


def test_the_notice_sent_to_friends_has_the_approved_paragraphs_in_place():
    notice = CHECKLIST.split("## Privacy notice", 1)[1].split("\n## ", 1)[0]
    lines = (line.lstrip("> ") for line in notice.splitlines())
    text = squash(" ".join(lines)).replace("**", "")
    assert f"and your workspace memberships and invitations. {STORED} It also keeps" in text
    assert WHO in text
    assert text.count("Who can see it.") == 1
    controls = text.index("Your controls.")
    assert controls < text.index(CONTROLS) < text.index("There are no database backups")
