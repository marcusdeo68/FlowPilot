"""Delete an unused Private inbox source from its details (0095)."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.write_limits import WRITE_LIMIT_DETAIL
from sqlalchemy import text
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

PROMPT = "Delete this source permanently? This cannot be undone."
WITH_SUGGESTION = PROMPT + " Its task suggestion is deleted too."


def post(page, path, payload=None, method="POST"):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    return lb.fetch(
        page,
        path,
        method=method,
        headers=headers,
        body=None if payload is None else json.dumps(payload),
    )


def inbox(page, origin, provider, sources, name="Source deletion"):
    """Create sources (optionally with a suggestion) and open the Private inbox."""
    from playwright.sync_api import expect

    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    base = f"/api/v2/workspaces/{workspace}"
    made = []
    for summary, *options in sources:
        reference = options[1] if len(options) > 1 else "synthetic:" + summary[:20]
        source = api(
            page,
            base + "/sources",
            {"reference": reference, "summary": summary, "excerpt": "Excerpt " + summary},
        )["id"]
        proposal = None
        if options and options[0]:
            proposal = api(page, f"{base}/sources/{source}/task-proposal", method="PUT")
        made.append((source, proposal))
    page.reload()
    lb.wait_for_workspace_list(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    page.get_by_role("button", name="Private inbox", exact=True).click()
    expect(page.get_by_role("list", name="Sources").get_by_role("listitem")).to_have_count(
        len(sources)
    )
    return base, made


def open_source(page, summary):
    from playwright.sync_api import expect

    sources = page.get_by_role("list", name="Sources")
    sources.get_by_role("button", name=summary, exact=True).click()
    expect(page.locator("#preview-summary")).to_have_text(summary)


def opener(page):
    return page.get_by_role("button", name="Delete permanently…", exact=True)


def test_delete_source_with_confirmation_and_focus(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors, dialogs = [], []
    page.on("pageerror", lambda error: errors.append(error))
    page.on("dialog", lambda dialog: dialogs.append(dialog.message))
    hostile = '<img src=x onerror="window.injected=1">Pasted by mistake'
    base, ((source, _), _) = inbox(page, origin, provider, [(hostile,), ("Keep this one",)])
    open_source(page, hostile)
    expect(page.locator("#source-detail img")).to_have_count(0)
    expect(page.locator("#source-delete-hint")).to_be_hidden()
    button = opener(page)
    button.focus()
    page.keyboard.press("Enter")
    group = page.get_by_role("group", name=PROMPT)
    expect(group).to_be_visible()
    keep = group.get_by_role("button", name="Keep source", exact=True)
    confirm = group.get_by_role("button", name="Delete source", exact=True)
    expect(keep).to_be_focused()
    expect(confirm).to_have_accessible_description(PROMPT)
    assert hostile not in group.inner_text()
    expect(button).to_be_hidden()
    # The rest of the inbox waits for an answer.
    expect(page.get_by_role("button", name="Refresh inbox", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Close source details", exact=True)).to_be_disabled()
    expect(
        page.get_by_role("list", name="Sources").get_by_role("button", name="Keep this one")
    ).to_be_disabled()

    keep.click()
    expect(group).to_have_count(0)
    expect(button).to_be_focused()
    page.keyboard.press("Enter")
    expect(keep).to_be_focused()
    page.keyboard.press("Escape")
    expect(group).to_have_count(0)
    expect(button).to_be_focused()

    page.keyboard.press("Enter")
    page.keyboard.press("Shift+Tab")
    expect(confirm).to_be_focused()
    url = origin + f"{base}/sources/{source}/delete"
    with page.expect_response(url) as deleted:
        page.keyboard.press("Enter")
    assert deleted.value.status == 204
    assert deleted.value.request.post_data is None
    expect(page.get_by_text("Source deleted.", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Refresh inbox", exact=True)).to_be_focused()
    sources = page.get_by_role("list", name="Sources")
    expect(sources.get_by_role("button", name="Keep this one", exact=True)).to_be_visible()
    expect(sources.get_by_role("listitem")).to_have_count(1)
    expect(page.locator("#source-detail")).to_be_hidden()
    assert page.evaluate("window.injected") is None
    assert errors == [] and dialogs == []


def test_pending_suggestion_is_deleted_with_its_source(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, proposal),) = inbox(page, origin, provider, [("Suggested source", True)])
    open_source(page, "Suggested source")
    expect(page.locator("#proposal-state")).to_have_text("Pending review")
    opener(page).click()
    group = page.get_by_role("group", name=WITH_SUGGESTION)
    with page.expect_response(origin + f"{base}/sources/{source}/delete") as deleted:
        group.get_by_role("button", name="Delete source", exact=True).click()
    assert deleted.value.status == 204
    expect(page.get_by_text("No sources yet.", exact=True)).to_be_visible()
    assert lb.fetch(page, f"{base}/proposals/{proposal['id']}")["status"] == 404


def test_source_used_by_a_task_explains_how_to_delete_it(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, proposal),) = inbox(page, origin, provider, [("Evidence source", True)])
    accepted = api(
        page,
        f"{base}/proposals/{proposal['id']}/review",
        {"decision": "accept", "expected_version": proposal["version"]},
    )
    page.get_by_role("button", name="Refresh inbox", exact=True).click()
    open_source(page, "Evidence source")
    expect(page.locator("#proposal-state")).to_have_text("Accepted")
    expect(opener(page)).to_be_hidden()
    expect(
        page.get_by_text(
            "A task uses this source. To delete it, cancel and delete that task first; shared tasks cannot be deleted."
        )
    ).to_be_visible()
    # Cancel and delete the task (0092), then the source can go.
    work = f"{base}/work/{accepted['work_id']}"
    task = json.loads(lb.fetch(page, work)["text"])
    canceled = api(
        page, work + "/transitions", {"target": "canceled", "expected_version": task["version"]}
    )
    assert post(page, work + "/delete", {"expected_version": canceled["version"]})["status"] == 204
    page.get_by_role("button", name="Close source details", exact=True).click()
    open_source(page, "Evidence source")
    expect(page.locator("#proposal-state")).to_have_text("Accepted. Its task was deleted.")
    expect(page.locator("#source-delete-hint")).to_be_hidden()
    opener(page).click()
    with page.expect_response(origin + f"{base}/sources/{source}/delete") as deleted:
        page.get_by_role("button", name="Delete source", exact=True).click()
    assert deleted.value.status == 204


def test_source_that_became_evidence_asks_for_reload(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, proposal),) = inbox(page, origin, provider, [("Accepted elsewhere", True)])
    open_source(page, "Accepted elsewhere")
    opener(page).click()
    api(
        page,
        f"{base}/proposals/{proposal['id']}/review",
        {"decision": "accept", "expected_version": proposal["version"]},
    )
    with page.expect_response(origin + f"{base}/sources/{source}/delete") as refused:
        page.get_by_role("button", name="Delete source", exact=True).click()
    assert refused.value.status == 409
    expect(
        page.get_by_text(
            "This source is now task evidence or its suggestion changed. Reload the source details.",
            exact=True,
        )
    ).to_be_visible()
    reload = page.get_by_role("button", name="Reload source details", exact=True)
    expect(reload).to_be_focused()
    expect(opener(page)).to_be_hidden()
    reload.click()
    expect(page.locator("#proposal-state")).to_have_text("Accepted")
    expect(page.locator("#source-delete-hint")).to_be_visible()


def test_lost_delete_response_asks_to_check(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, _),) = inbox(page, origin, provider, [("Lost response",)])
    url = origin + f"{base}/sources/{source}/delete"
    page.route(url, lambda route: route.abort(), times=1)
    open_source(page, "Lost response")
    opener(page).click()
    page.get_by_role("button", name="Delete source", exact=True).click()
    expect(
        page.get_by_text("Could not confirm the deletion. Reload the source details to check.")
    ).to_be_visible()
    reload = page.get_by_role("button", name="Reload source details", exact=True)
    expect(reload).to_be_focused()
    reload.click()
    # The request never reached the server, so the source is still there.
    expect(opener(page)).to_be_visible()


def test_limited_delete_can_be_retried(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, _),) = inbox(page, origin, provider, [("Limited delete",)])
    url = origin + f"{base}/sources/{source}/delete"
    page.route(
        url,
        lambda route: route.fulfill(
            status=429,
            headers={"Retry-After": "30", "Content-Type": "application/json"},
            body=json.dumps({"detail": WRITE_LIMIT_DETAIL}),
        ),
        times=1,
    )
    open_source(page, "Limited delete")
    opener(page).click()
    confirm = page.get_by_role("button", name="Delete source", exact=True)
    confirm.click()
    expect(
        page.get_by_text("Not deleted yet. Wait a moment, then try again.", exact=True)
    ).to_be_visible()
    expect(page.locator("#write-limit-status")).to_contain_text("faster than FlowPilot allows")
    expect(confirm).to_be_enabled()
    expect(confirm).to_be_focused()
    with page.expect_response(url) as retried:
        confirm.click()
    assert retried.value.status == 204
    expect(page.get_by_text("Source deleted.", exact=True)).to_be_visible()


def test_source_deleted_elsewhere_is_forgotten(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, _),) = inbox(page, origin, provider, [("Deleted elsewhere",)])
    open_source(page, "Deleted elsewhere")
    opener(page).click()
    assert post(page, f"{base}/sources/{source}/delete")["status"] == 204
    with page.expect_response(origin + f"{base}/sources/{source}/delete") as gone:
        page.get_by_role("button", name="Delete source", exact=True).click()
    assert gone.value.status == 404
    expect(
        page.get_by_text("This source or suggestion is unavailable. Refresh the inbox.", exact=True)
    ).to_be_visible()
    expect(page.get_by_role("button", name="Refresh inbox", exact=True)).to_be_focused()
    expect(page.locator("#source-detail")).to_be_hidden()


def test_read_only_member_and_ai_copies(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, ((ai_source, _),) = inbox(
        page, origin, provider, [("AI candidate", False, "ai-suggestion:synthetic:1")]
    )
    open_source(page, "AI candidate")
    opener(page).click()
    expect(
        page.get_by_role(
            "group", name=PROMPT + " Other suggestions from the same text keep their own copy."
        )
    ).to_be_visible()
    page.keyboard.press("Escape")
    workspace = page.get_by_label("Workspace", exact=True).input_value()
    with pg[0].begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=CAST(:ws AS uuid)"),
            {"ws": workspace},
        )
    page.reload()
    lb.wait_for_workspace_list(page)
    page.get_by_label("Workspace", exact=True).select_option(workspace)
    page.get_by_role("button", name="Private inbox", exact=True).click()
    open_source(page, "AI candidate")
    expect(page.locator("#preview-reference")).to_have_text("ai-suggestion:synthetic:1")
    expect(page.locator("#delete-source")).to_be_hidden()
    expect(page.locator("#source-delete-hint")).to_be_hidden()


def test_denied_delete_explains_and_focuses_refresh(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    base, ((source, _),) = inbox(page, origin, provider, [("Access changed",)])
    url = origin + f"{base}/sources/{source}/delete"
    page.route(url, lambda route: route.fulfill(status=403), times=1)
    open_source(page, "Access changed")
    opener(page).click()
    page.keyboard.press("Shift+Tab")
    expect(page.get_by_role("button", name="Delete source", exact=True)).to_be_focused()
    with page.expect_response(url) as denied:
        page.keyboard.press("Enter")
    assert denied.value.status == 403
    expect(page.locator("#inbox-status")).to_have_text(
        "Inbox access changed. Refresh the inbox to browse or refresh workspaces before writing."
    )
    expect(page.locator("#source-detail")).to_be_hidden()
    expect(page.get_by_role("button", name="Refresh inbox", exact=True)).to_be_focused()


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_delete_confirmation_fits_phones_and_passes_axe(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    inbox(page, origin, provider, [("Phone source " + "word " * 20, True)])
    page.get_by_role("list", name="Sources").get_by_role("button").first.click()
    opener(page).click()
    expect(page.get_by_role("button", name="Keep source", exact=True)).to_be_focused()
    mobile.check(page, "source delete confirmation", 360)
