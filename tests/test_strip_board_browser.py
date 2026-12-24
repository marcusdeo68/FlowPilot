"""The strip board look: what holder color and position say, and one filled button per view."""

from datetime import date, timedelta

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_invitation_notice_browser import invite
from test_task_checklist_browser import api
from test_work_cards_browser import css, token

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def filled(page):
    """Name every visible button painted as the main action, wherever it is on the page."""
    key = token(page, "--fp-accent")
    buttons = page.locator("button:visible").all()
    return [b.text_content().strip() for b in buttons if css(b, "backgroundColor") == key]


@pytest.mark.parametrize("width", [1440, 390])
def test_late_strips_slide_out_on_today_only(login_browser, width):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Strips")
    day = date.fromisoformat(page.evaluate("() => localDate()"))
    for index in range(4):
        lb.seed_browser_work(
            page, workspace, [f"Late {index}"], due_date=str(day - timedelta(days=9 - index))
        )
    lb.seed_browser_work(page, workspace, ["Due now"], due_date=str(day))
    lb.seed_browser_work(page, workspace, ["Any time"])
    page.set_viewport_size({"width": width, "height": 900})
    page.reload()
    lb.wait_for_workspace_list(page)

    def slid():
        bay = page.locator("#work-items").bounding_box()
        edge = bay["x"] + bay["width"]
        return [
            row.locator("strong").first.text_content()
            for row in rows.all()
            if (box := row.bounding_box())["x"] + box["width"] > edge
        ]

    rows = page.locator("#work-items > li")
    mobile.view(page, "Today")
    expect(rows).to_have_count(5)
    assert slid() == ["Late 0", "Late 1", "Late 2"]
    mobile.assert_no_overflow(page, "Today with late strips", width)
    holder = "button.row-action"
    late, due = (rows.filter(has_text=t).locator(holder) for t in ("Late 3", "Due now"))
    assert css(late, "backgroundColor") == token(page, "--fp-late")
    assert css(due, "backgroundColor") == token(page, "--fp-due")

    mobile.view(page, "Work items")
    expect(rows).to_have_count(6)
    assert slid() == []
    plain = rows.filter(has_text="Any time")
    assert css(plain.locator(holder), "backgroundColor") == token(page, "--fp-plain")
    # Left out for the eye only: assistive technology still reads both.
    snapshot = plain.aria_snapshot().lower()
    assert "open" in snapshot and "normal" in snapshot
    for cell in (".row-status", ".row-priority"):
        assert plain.locator(cell).bounding_box()["width"] <= 1


def test_each_view_has_one_filled_button(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Keys")
    for view, name in (
        ("Today", "New task"),
        ("Work items", "New task"),
        ("Calendar", "New event"),
        ("Private inbox", "Add source"),
        ("Notes", "New note"),
        ("Workspace access", "Send invitation"),
    ):
        mobile.view(page, view)
        expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()
        assert filled(page) == [name], view

    for view, opener, name, closer in (
        ("Work items", "New task", "Create task", "Cancel"),
        ("Work items", "New event", "Create event", "Close event editor"),
        ("Private inbox", "Add source", "Save source", "Close source form"),
        ("Notes", "New note", "Save note", "Close note editor"),
    ):
        mobile.view(page, view)
        page.get_by_role("button", name=opener, exact=True).click()
        expect(page.get_by_role("button", name=name, exact=True)).to_be_visible()
        assert filled(page) == [name], name
        page.get_by_role("button", name=closer, exact=True).click()

    # Feedback opens above the view and takes the filled button from it, Calendar's included.
    for view, name in (("Calendar", "New event"), ("Today", "New task")):
        mobile.view(page, view)
        page.get_by_role("button", name="Feedback", exact=True).click()
        expect(page.get_by_role("heading", name="Send feedback")).to_be_visible()
        assert filled(page) == ["Send feedback"], view
        page.get_by_role("button", name="Close feedback", exact=True).click()
        assert filled(page) == [name], view


@pytest.mark.parametrize("width", [390, 320])
def test_the_date_stays_beside_the_other_facts_on_phones(login_browser, width):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Phone rows")
    project = api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": "Community workshop"})
    body = {
        "item": {"kind": "task", "title": "Book hall", "due_date": "2030-12-28"},
        "priority": "high",
        "project_id": project["id"],
    }
    made = api(page, f"/api/v2/workspaces/{workspace}/work", body)
    for target in ("active", "blocked"):
        move = {"expected_version": made["version"], "target": target}
        made = api(page, f"/api/v2/workspaces/{workspace}/work/{made['id']}/transitions", move)
    page.set_viewport_size({"width": width, "height": 800})
    page.reload()
    lb.wait_for_workspace_list(page)
    middles = [
        (box := page.locator(f"#work-items .row-{fact}").bounding_box())["y"] + box["height"] / 2
        for fact in ("status", "priority", "date")
    ]
    assert max(middles) - min(middles) < 6, middles
    # Beside them if there is room, or else on its own line: never a sliver.
    assert page.locator(".row-project").bounding_box()["width"] >= 60
    mobile.assert_no_overflow(page, "a task with every fact", width)


def test_a_project_name_stays_readable_beside_open_details(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Narrow list")
    project = api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": "Community workshop"})
    task = {"kind": "task", "title": "Print badges"}
    api(page, f"/api/v2/workspaces/{workspace}/work", {"item": task, "project_id": project["id"]})
    page.set_viewport_size({"width": 1440, "height": 900})
    page.reload()
    lb.wait_for_workspace_list(page)
    page.locator("#work-items .work-entry > summary").click()
    cut = page.locator(".row-project > span").evaluate(
        "e => [e.scrollWidth > e.clientWidth, e.scrollHeight > e.clientHeight + 1]"
    )
    assert cut == [False, False]


def test_the_rail_fits_or_keeps_sign_out_in_sight_with_a_notice(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    invite(pg, provider, ["Synthetic book club"])
    page.set_viewport_size({"width": 1440, "height": 900})
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Rail")
    for name in ("Garden", "Library", "Market"):
        api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": name})
    page.reload()
    lb.wait_for_workspace_list(page)
    expect(page.locator("#invitation-notice")).to_be_visible()
    rail = page.locator(".app-sidebar > section")
    assert rail.evaluate("e => e.scrollHeight <= e.clientHeight")

    # Too short for everything: the end stays, and keyboard focus is never under it.
    page.set_viewport_size({"width": 1024, "height": 700})
    sign_out = page.get_by_role("button", name="Sign out", exact=True)
    expect(sign_out).to_be_in_viewport(ratio=1)
    settings = page.locator("#sidebar-settings > summary")
    settings.focus()
    end = page.locator("#workspace-menu-panel > .account").bounding_box()
    box = settings.bounding_box()
    assert box["y"] + box["height"] <= end["y"] + 1

    # An open panel gets the room back.
    settings.press("Enter")
    account = page.locator("#workspace-menu-panel > .account")
    assert css(account, "position") == "static"
    mobile.run_axe(page, "rail with a notice and open settings")

    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator("#invitation-notice").bounding_box()["height"] <= 60
