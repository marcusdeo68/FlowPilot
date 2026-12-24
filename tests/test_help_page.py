"""The in-app Help page: a static copy of the friend guide (0107a)."""

import re
from html import unescape
from pathlib import Path

import flowpilot_api
import pytest
from fastapi.testclient import TestClient
from flowpilot_api.workspace_api import create_workspace_app

ROOT = Path(__file__).resolve().parents[1]
WEB = Path(flowpilot_api.__file__).with_name("web")
HELP = (WEB / "help.html").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "PILOT_GUIDE.md").read_text(encoding="utf-8")
ORIGIN = "https://app.flowpilot.example"
HELP_CSP = (
    "default-src 'none'; style-src 'self'; font-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'none'"
)
NAVIGATE = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


def squash(text):
    return " ".join(unescape(text).split())


def friend_section():
    return GUIDE.split("## For friends", 1)[1].split("## Owner runbook", 1)[0]


def owner_section():
    return GUIDE.split("## Owner runbook", 1)[1]


def help_headings():
    return {
        squash(re.sub(r"<[^>]+>", "", h)) for h in re.findall(r"<h2[^>]*>(.*?)</h2>", HELP, re.S)
    }


def test_help_keeps_every_friend_heading_and_label():
    """Editing the friend guide without the Help page (or the reverse) fails here."""
    friends = friend_section()
    headings = [line[4:].strip() for line in friends.splitlines() if line.startswith("### ")]
    assert headings and set(headings) == help_headings()
    labels = {squash(label) for label in re.findall(r"\*\*(.+?)\*\*", friends, re.S)}
    strong = {squash(s) for s in re.findall(r"<strong>(.*?)</strong>", HELP, re.S)}
    assert labels and labels <= strong, sorted(labels - strong)
    assert strong <= labels, sorted(strong - labels)


def test_help_leaves_out_owner_material_and_runs_no_code():
    owner = [line[4:].strip() for line in owner_section().splitlines() if line.startswith("### ")]
    assert owner
    text = squash(re.sub(r"<[^>]+>", " ", HELP))
    for heading in owner:
        assert heading not in text
    lowered = HELP.lower()
    for marker in (
        "<script",
        "<iframe",
        "<form",
        "<img",
        "<object",
        "<embed",
        "<base",
        "http-equiv",
        "javascript:",
    ):
        assert marker not in lowered
    assert not re.search(r"<[^>]*\son[a-z]+\s*=", HELP, re.IGNORECASE)
    assert "list_feedback" not in HELP
    assert set(re.findall(r'(?:href|src)="([^"]+)"', HELP)) == {
        "/api/v2/workspace.css",
        "/api/v2/workspace",
    }
    assert "**FlowPilot keeps no backups.**" in friend_section()


@pytest.mark.postgres
@pytest.mark.parametrize("site", ["same-origin", "cross-site"])
def test_help_page_is_static_and_opens_from_links(pg, token_tools, site):
    _, verifier, _ = token_tools
    app = create_workspace_app(engine=pg[0], verifier=verifier, hosted=True, browser_origin=ORIGIN)
    with TestClient(app, base_url=ORIGIN) as client:
        shown = client.get("/api/v2/help", headers={"Sec-Fetch-Site": site, **NAVIGATE})
        assert shown.status_code == 200
        assert shown.headers["content-type"].startswith("text/html")
        assert shown.headers["content-security-policy"] == HELP_CSP
        assert shown.headers["cache-control"] == "no-store"
        assert "set-cookie" not in shown.headers
        assert shown.text == HELP
        font = client.get("/api/v2/archivo-latin.woff2")
        assert font.status_code == 200
        assert font.headers["content-type"] == "font/woff2"
        assert font.content.startswith(b"wOF2")
        assert font.content == (WEB / "archivo-latin.woff2").read_bytes()
        assert "set-cookie" not in font.headers
        notice = client.get("/api/v2/Archivo-OFL.txt")
        assert notice.status_code == 200
        assert "The Archivo Project Authors" in notice.text
        assert "SIL Open Font License" in notice.text
        # The font it replaced is gone, not left behind unused.
        assert client.get("/api/v2/inter-latin.woff2").status_code == 404
        framed = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}
        expected = 200 if site == "same-origin" else 403
        assert client.get("/api/v2/help", headers=framed).status_code == expected
        assert client.post("/api/v2/help").status_code == 405
        shell = client.get("/api/v2/workspace").text
        assert '<a id="open-help" href="/api/v2/help" target="_blank" rel="noopener"' in shell


def test_guides_name_auth0s_reset_password_link():
    """Auth0's live sign-in page says Reset password (2026-12-14 live check)."""
    import re

    root = Path(__file__).resolve().parents[1]
    for path in (
        root / "docs" / "PILOT_GUIDE.md",
        root / "docs" / "PILOT_CHECKLIST.md",
        root / "services" / "api" / "src" / "flowpilot_api" / "web" / "help.html",
    ):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"Forgot\s+password", text), path.name
        assert re.search(r"Reset\s+(?:</?strong>\s*)?password", text), path.name
