"""Your data in Chromium: download, permanent leave, last owner, and phone/axe checks."""

import json
from uuid import uuid4

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def join_team(page, origin, provider, pg):
    """Sign in, then become a member of a workspace someone else owns."""
    lb.open_workspace(page, origin, provider)
    own = lb.create_workspace_in_browser(page, origin, "Own workspace")
    me = json.loads(lb.fetch(page, "/api/v2/me")["text"])["id"]
    team, owner = uuid4(), uuid4()
    with pg[0].begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, :iss, 'team-owner')"),
            {"id": owner, "iss": provider},
        )
        connection.execute(
            text("INSERT INTO workspaces (id, name) VALUES (:id, 'Team workspace')"), {"id": team}
        )
        for user, role in ((owner, "owner"), (me, "member")):
            connection.execute(
                text("""INSERT INTO memberships (workspace_id, user_id, role)
                VALUES (:w, :u, :r)"""),
                {"w": team, "u": user, "r": role},
            )
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    headers = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
    note = lb.fetch(
        page,
        f"/api/v2/workspaces/{team}/notes",
        method="POST",
        headers=headers,
        body=json.dumps({"body": "Team private note"}),
    )
    assert note["status"] == 201
    shared = lb.fetch(
        page,
        f"/api/v2/workspaces/{team}/work",
        method="POST",
        headers=headers,
        body=json.dumps(
            {"item": {"kind": "task", "title": "Team shared task"}, "visibility": "workspace"}
        ),
    )
    assert shared["status"] == 201
    page.reload()
    page.get_by_label("Workspace", exact=True).select_option(str(team))
    return team, own, me


def test_download_and_leave_workspace(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    team, own, me = join_team(page, origin, provider, pg)
    page.get_by_role("button", name="Your data", exact=True).click()
    expect(page.locator("#leave-summary")).to_contain_text("Leaving is permanent")
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download my data", exact=True).click()
    path = downloaded.value.path()
    document = json.loads(open(path, encoding="utf-8").read())
    assert downloaded.value.suggested_filename.startswith(f"flowpilot-export-{team}-")
    assert [note["body"] for note in document["notes"]] == ["Team private note"]
    assert [item["data"]["title"] for item in document["work"]] == ["Team shared task"]
    expect(page.locator("#data-feedback")).to_have_text("Your data was downloaded.")

    leave = page.get_by_role("button", name="Leave workspace…", exact=True)
    leave.click()
    expect(page.locator("#leave-confirm-heading")).to_be_focused()
    expect(page.locator("#leave-details")).to_contain_text("1 private note")
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(leave).to_be_focused()
    leave.click()
    with page.expect_response(lambda r: r.url.endswith("/leave")) as left:
        page.get_by_role("button", name="Confirm leaving", exact=True).click()
    assert left.value.status == 200
    selector = page.get_by_label("Workspace", exact=True)
    expect(page.locator("#workspace-status")).to_contain_text("You left the workspace")
    expect(selector).to_be_focused()
    expect(selector.locator(f'option[value="{team}"]')).to_have_count(0)
    expect(selector).to_have_value(own)
    with pg[0].connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM notes WHERE owner_id=:u"), {"u": me}
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM work_items WHERE workspace_id=:w"), {"w": team}
            ).scalar_one()
            == 1
        )
    assert csp == []


def test_last_owner_sees_why_they_cannot_leave(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Solo workspace")
    page.get_by_role("button", name="Your data", exact=True).click()
    expect(page.locator("#leave-summary")).to_contain_text("only owner")
    expect(page.get_by_role("button", name="Leave workspace…")).to_be_hidden()
    expect(page.get_by_role("button", name="Download my data")).to_be_visible()


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_your_data_fits_phones_and_passes_axe(login_browser, login_browser_context, pg):
    page, _, origin, provider, _, _ = login_browser
    join_team(page, origin, provider, pg)
    page.get_by_role("button", name="Your data", exact=True).click()
    page.get_by_role("button", name="Download my data").wait_for()
    mobile.check(page, "your data", 360)
    page.get_by_role("button", name="Leave workspace…", exact=True).click()
    page.locator("#leave-confirm-heading").wait_for()
    mobile.check(page, "leave confirm", 360)


def test_sole_owner_deletes_workspace_after_typing_its_name(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Disposable workspace")
    page.get_by_role("button", name="Your data", exact=True).click()
    delete = page.get_by_role("button", name="Delete workspace permanently")
    confirm = page.get_by_label("Type Disposable workspace to confirm")
    expect(delete).to_be_disabled()
    confirm.fill("Disposable")
    expect(delete).to_be_disabled()
    confirm.fill("Disposable workspace")
    expect(delete).to_be_enabled()
    mobile.run_axe(page, "delete confirmation")
    with page.expect_response(lambda r: r.url.endswith("/delete")) as deleted:
        delete.click()
    assert deleted.value.status == 204
    expect(page.locator("#workspace-status")).to_contain_text("The workspace was deleted.")
    expect(page.locator("#first-run")).to_be_visible()
    with pg[0].connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM workspaces WHERE id=:w"), {"w": workspace}
            ).scalar_one()
            == 0
        )


def test_member_cannot_delete_shared_workspace(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    join_team(page, origin, provider, pg)
    page.get_by_role("button", name="Your data", exact=True).click()
    expect(page.locator("#delete-summary")).to_contain_text("Only an owner can delete")
    expect(page.get_by_role("button", name="Delete workspace permanently")).to_be_hidden()
