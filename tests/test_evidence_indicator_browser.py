"""View source evidence appears only on tasks with evidence the viewer may see (0084)."""

import json
from uuid import UUID

import pytest
import test_login_browser as lb
from browser_routing import keep_interception_on
from flowpilot_api.access import Role
from flowpilot_api.membership_service import MembershipService
from flowpilot_api.work_service import Principal

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

EVIDENCE = "View source evidence"


def row(page, title):
    return page.locator("#work-items > li").filter(has_text=title)


def show_work(page, view="all"):
    page.get_by_role("button", name="Work items", exact=True).click()
    page.get_by_label("Work view", exact=True).select_option(view)


def test_view_source_evidence_only_on_tasks_with_visible_evidence(login_browser, pg):
    from playwright.sync_api import expect

    page, context, origin, provider, sign, _ = login_browser
    service = MembershipService(pg[0])
    teammate = Principal(provider, "evidence-member")
    teammate_id = service.register_profile(teammate).id
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Evidence workspace")
    service.add_member(
        Principal(provider, "new-browser-user"), UUID(workspace), teammate_id, role=Role.MEMBER
    )
    base = f"/api/v2/workspaces/{workspace}"
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    headers = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
    manual = lb.fetch(
        page,
        base + "/work",
        method="POST",
        headers=headers,
        body=json.dumps(
            {"item": {"kind": "task", "title": "Typed by hand"}, "visibility": "workspace"}
        ),
    )
    assert manual["status"] == 201

    # The owner's accepted inbox task links their private source; a typed task has none.
    inbox_id = lb.accept_inbox_task(page, "Owner inbox task")
    show_work(page)
    owned = row(page, "Owner inbox task")
    lb.open_more_actions(owned)
    expect(owned.get_by_role("button", name=EVIDENCE, exact=True)).to_be_visible()
    expect(
        row(page, "Typed by hand").get_by_role("button", name=EVIDENCE, include_hidden=True)
    ).to_have_count(0)
    owned.get_by_role("button", name=EVIDENCE, exact=True).click()
    expect(owned.get_by_text("The original source excerpt", exact=True)).to_be_visible()
    # A status change re-renders the row from the server response; the button stays.
    with page.expect_response("**/transitions") as started:
        owned.get_by_role("button", name="Start task", exact=True).click()
    assert started.value.status == 200
    expect(owned.get_by_role("button", name=EVIDENCE, exact=True)).to_be_visible()

    # Sharing the task does not share its private evidence, so no one else sees a button.
    task = json.loads(lb.fetch(page, base + f"/work/{inbox_id}")["text"])
    shared = lb.fetch(
        page,
        base + f"/work/{inbox_id}/share",
        method="POST",
        headers=headers,
        body=json.dumps({"expected_version": task["version"]}),
    )
    assert shared["status"] == 200
    assert json.loads(shared["text"])["has_evidence"] is True

    browser = context.browser
    assert browser is not None
    member_context = browser.new_context()
    keep_interception_on(member_context)
    try:
        member = member_context.new_page()
        member.goto(origin + "/api/v2/test-login-browser")
        issued = lb.fetch(
            member,
            "/api/v2/session",
            method="POST",
            headers={"Authorization": f"Bearer {sign('evidence-member')}"},
        )
        assert issued["status"] == 201
        member.goto(origin + "/api/v2/workspace")
        expect(member.get_by_label("Workspace", exact=True)).to_have_value(workspace)
        show_work(member, "workspace")
        expect(row(member, "Owner inbox task")).to_be_visible()
        expect(
            row(member, "Owner inbox task").get_by_role(
                "button", name=EVIDENCE, include_hidden=True
            )
        ).to_have_count(0)
        expect(
            row(member, "Typed by hand").get_by_role("button", name=EVIDENCE, include_hidden=True)
        ).to_have_count(0)

        # The member's own accepted inbox task shows the button for them.
        lb.accept_inbox_task(member, "Member inbox task")
        show_work(member)
        mine = row(member, "Member inbox task")
        lb.open_more_actions(mine)
        expect(mine.get_by_role("button", name=EVIDENCE, exact=True)).to_be_visible()
        # Evidence erased after the list loaded still reports that none is available.
        member.route("**/evidence", lambda route: route.fulfill(json=[]), times=1)
        mine.get_by_role("button", name=EVIDENCE, exact=True).click()
        expect(mine.get_by_text("No source evidence available.", exact=True)).to_be_visible()
    finally:
        member_context.close()

    # The owner still sees the button on their own shared task.
    show_work(page, "workspace")
    lb.open_more_actions(row(page, "Owner inbox task"))
    expect(row(page, "Owner inbox task").get_by_role("button", name=EVIDENCE)).to_be_visible()

    # A read-only session keeps the button (reading evidence is not a write) and opens it.
    context.clear_cookies()
    page.goto(origin + "/api/v2/test-login-browser")
    reader = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": f"Bearer {sign('new-browser-user', scope='flowpilot:read')}"},
    )
    assert reader["status"] == 201
    assert json.loads(reader["text"])["can_write"] is False
    page.goto(origin + "/api/v2/workspace")
    show_work(page)
    read_row = row(page, "Owner inbox task")
    lb.open_more_actions(read_row)
    expect(read_row.get_by_role("button")).to_have_text([EVIDENCE])
    read_row.get_by_role("button", name=EVIDENCE, exact=True).click()
    expect(read_row.get_by_text("The original source excerpt", exact=True)).to_be_visible()
    expect(row(page, "Typed by hand").get_by_role("button", include_hidden=True)).to_have_count(0)
