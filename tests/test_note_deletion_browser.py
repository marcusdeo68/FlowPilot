"""Delete an archived note permanently from the Notes view (0091)."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.write_limits import WRITE_LIMIT_DETAIL
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

PROMPT = (
    "Delete this note permanently? This cannot be undone. "
    "Copies already sent to your Private inbox stay there."
)


def write(page, path, method, payload):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    result = lb.fetch(
        page,
        path,
        method=method,
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=json.dumps(payload),
    )
    assert result["status"] in (200, 201), result
    return json.loads(result["text"])


def archived_notes(page, origin, provider, bodies, name="Note deletion"):
    """Create and archive notes, then open the archived Notes view."""
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    path = f"/api/v2/workspaces/{workspace}/notes"
    notes = []
    for body in bodies:
        note = write(page, path, "POST", {"body": body})
        notes.append(
            write(
                page,
                f"{path}/{note['id']}/state",
                "POST",
                {"expected_version": 1, "archived": True},
            )
        )
    page.get_by_role("button", name="Notes", exact=True).click()
    page.get_by_label("Note view", exact=True).select_option("archived")
    return workspace, path, notes


def cards(page):
    return page.get_by_role("list", name="Private notes", exact=True)


def test_delete_archived_note_with_confirmation_and_focus(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    hostile = '<img src=x onerror="window.injected=1">Old plan'
    workspace, path, (gone, kept) = archived_notes(
        page, origin, provider, [hostile, "Keep this archived note"]
    )
    write(page, path, "POST", {"body": "Active note stays"})
    expect(cards(page).get_by_text(hostile, exact=True)).to_be_visible()
    expect(cards(page).locator("img")).to_have_count(0)
    removes = page.get_by_role("button", name="Delete permanently…", exact=True)
    expect(removes).to_have_count(2)

    # Active notes never offer deletion.
    view = page.get_by_label("Note view", exact=True)
    view.select_option("active")
    expect(cards(page).get_by_text("Active note stays", exact=True)).to_be_visible()
    expect(removes).to_have_count(0)
    view.select_option("archived")
    expect(removes).to_have_count(2)

    card = cards(page).get_by_role("listitem").filter(has_text=hostile)
    opener = card.get_by_role("button", name="Delete permanently…", exact=True)
    opener.focus()
    page.keyboard.press("Enter")
    group = card.get_by_role("group", name=PROMPT)
    expect(group).to_be_visible()
    keep = group.get_by_role("button", name="Keep note", exact=True)
    confirm = group.get_by_role("button", name="Delete note", exact=True)
    expect(keep).to_be_focused()
    expect(confirm).to_have_accessible_description(PROMPT)
    assert hostile not in group.inner_text()
    expect(card.get_by_role("button", name="Restore note", exact=True)).to_be_hidden()

    # Keep closes the prompt and returns focus; Escape does too.
    keep.click()
    expect(group).to_have_count(0)
    expect(opener).to_be_focused()
    page.keyboard.press("Enter")
    expect(keep).to_be_focused()
    page.keyboard.press("Escape")
    expect(group).to_have_count(0)
    expect(opener).to_be_focused()

    # Only one confirmation is open at a time.
    other = cards(page).get_by_role("listitem").filter(has_text="Keep this archived note")
    opener.click()
    other.get_by_role("button", name="Delete permanently…", exact=True).click()
    expect(cards(page).get_by_role("group")).to_have_count(1)
    expect(other.get_by_role("group")).to_be_visible()
    other.get_by_role("button", name="Keep note", exact=True).click()

    opener.click()
    expect(keep).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(confirm).to_be_focused()
    url = origin + f"{path}/{gone['id']}/delete"
    with page.expect_response(url) as deleted:
        page.keyboard.press("Enter")
    assert deleted.value.status == 204
    assert deleted.value.request.post_data_json == {"expected_version": 2}
    expect(page.get_by_text("Note deleted.", exact=True)).to_be_visible()
    expect(view).to_be_focused()
    expect(cards(page).get_by_text(hostile, exact=True)).to_have_count(0)
    expect(cards(page).get_by_text("Keep this archived note", exact=True)).to_be_visible()
    assert kept["archived"] is True
    assert page.evaluate("window.injected") is None
    assert errors == []
    view.select_option("active")
    expect(cards(page).get_by_text("Active note stays", exact=True)).to_be_visible()


def test_stale_delete_asks_for_refresh(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, path, (note,) = archived_notes(page, origin, provider, ["Changed elsewhere"])
    url = f"{path}/{note['id']}"
    write(page, url + "/state", "POST", {"expected_version": 2, "archived": False})
    write(page, url + "/state", "POST", {"expected_version": 3, "archived": True})
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    with page.expect_response(origin + url + "/delete") as stale:
        page.get_by_role("button", name="Delete note", exact=True).click()
    assert stale.value.status == 409
    expect(page.get_by_text("This note changed. Refresh your notes.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Delete note", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Refresh notes", exact=True).click()
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    with page.expect_response(origin + url + "/delete") as retried:
        page.get_by_role("button", name="Delete note", exact=True).click()
    assert retried.value.status == 204
    assert retried.value.request.post_data_json == {"expected_version": 4}
    expect(page.get_by_text("No archived notes.", exact=True)).to_be_visible()


def test_lost_delete_response_locks_navigation_then_refreshes(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, path, (note,) = archived_notes(page, origin, provider, ["Lost response"])
    url = origin + f"{path}/{note['id']}/delete"
    held = []
    page.route(url, lambda route: held.append(route))
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    page.get_by_role("button", name="Delete note", exact=True).click()
    expect(page.get_by_text("Deleting note…", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Work items", exact=True)).to_be_disabled()
    expect(page.get_by_label("Workspace", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Delete note", exact=True)).to_be_disabled()
    route = held.pop()
    assert route.fetch().status == 204
    route.fulfill(status=503)
    page.unroute(url)
    expect(
        page.get_by_text("Could not confirm the deletion. Refresh your notes.", exact=True)
    ).to_be_visible()
    expect(page.get_by_role("button", name="Work items", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Refresh notes", exact=True).click()
    expect(page.get_by_text("No archived notes.", exact=True)).to_be_visible()


def test_limited_delete_can_be_retried(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, path, (note,) = archived_notes(page, origin, provider, ["Limited delete"])
    url = origin + f"{path}/{note['id']}/delete"
    page.route(
        url,
        lambda route: route.fulfill(
            status=429,
            headers={"Retry-After": "30", "Content-Type": "application/json"},
            body=json.dumps({"detail": WRITE_LIMIT_DETAIL}),
        ),
        times=1,
    )
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    confirm = page.get_by_role("button", name="Delete note", exact=True)
    confirm.click()
    expect(
        page.get_by_text("Not deleted yet. Wait a moment, then try again.", exact=True)
    ).to_be_visible()
    expect(page.locator("#write-limit-status")).to_contain_text("faster than FlowPilot allows")
    expect(confirm).to_be_enabled()
    with page.expect_response(url) as retried:
        confirm.click()
    assert retried.value.status == 204
    expect(page.get_by_text("No archived notes.", exact=True)).to_be_visible()


def test_read_only_member_sees_no_delete(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _, _ = archived_notes(page, origin, provider, ["Read only archive"])
    with pg[0].begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=CAST(:ws AS uuid)"),
            {"ws": workspace},
        )
    page.reload()
    lb.wait_for_workspace_list(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    page.get_by_role("button", name="Notes", exact=True).click()
    page.get_by_label("Note view", exact=True).select_option("archived")
    expect(cards(page).get_by_text("Read only archive", exact=True)).to_be_visible()
    expect(cards(page).get_by_role("button")).to_have_count(0)


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_delete_confirmation_fits_phones_and_passes_axe(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    archived_notes(page, origin, provider, ["Phone archive " + "word " * 40])
    page.get_by_role("button", name="Delete permanently…", exact=True).click()
    expect(page.get_by_role("button", name="Keep note", exact=True)).to_be_focused()
    mobile.check(page, "note delete confirmation", 360)
