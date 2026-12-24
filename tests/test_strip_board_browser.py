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


def test_the_longest_project_name_never_widens_the_menu(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Long names")
    for name in ("Kitchen renovation " * 5 + "plans", "x" * 100):
        assert len(name) == 100
        api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": name})
    for width in (320, 390, 641, 768, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        page.reload()
        lb.wait_for_workspace_list(page)
        lb.open_navigation(page)
        projects = page.locator("#project-destinations button")
        expect(projects).to_have_count(2)
        expect(projects.last).to_be_visible()
        mobile.assert_no_overflow(page, f"menu with long project names, {width}", width)


def test_the_brand_stays_on_one_line_beside_the_collapse_button(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Half window")
    for width in (641, 768, 960, 961, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        lines, right = page.locator(".app-sidebar .brand").evaluate(
            """e => {
                const range = document.createRange();
                range.selectNodeContents(e.lastChild);
                const boxes = [...range.getClientRects()];
                return [new Set(boxes.map(b => Math.round(b.top))).size, boxes.at(-1).right];
            }"""
        )
        button = page.get_by_role("button", name="Collapse sidebar", exact=True).bounding_box()
        rail = page.locator("#app-sidebar").bounding_box()
        assert lines == 1, width
        assert right <= button["x"], (width, right, button)
        assert button["x"] + button["width"] <= rail["width"], (width, button, rail)


def test_errors_in_the_rail_are_red_enough_to_see(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Rail errors")
    page.get_by_role("button", name="New workspace", exact=True).click()
    page.get_by_label("Workspace name", exact=True).fill("Second")
    page.route(
        "**/api/v2/workspaces",
        lambda r: r.fulfill(status=503) if r.request.method == "POST" else r.continue_(),
    )
    page.get_by_role("button", name="Create workspace", exact=True).click()
    status = page.locator("#create-status")
    expect(status).to_have_attribute("data-tone", "error")
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        assert css(status, "color") == token(page, "--fp-header-alert"), scheme
    page.evaluate(
        "() => { document.querySelector('#workspace-status').textContent = 'Could not load.' }"
    )
    refused = page.locator("#workspace-status")
    expect(refused).to_have_attribute("data-tone", "error")
    assert css(refused, "color") == token(page, "--fp-header-alert")


def test_the_deadline_list_says_today_and_overdue_in_words(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Deadline words")
    day = date.fromisoformat(page.evaluate("() => localDate()"))
    for title, days in (("Was due", -1), ("Is due", 0), ("Will be due", 1)):
        lb.seed_browser_work(page, workspace, [title], due_date=str(day + timedelta(days=days)))
    mobile.view(page, "Calendar")
    page.locator("#schedule-list").click()
    page.locator("#deadline-from-date").fill(str(day - timedelta(days=3)))
    page.locator("#schedule-deadline-filter button[type=submit]").click()
    rows = page.locator("#schedule-deadline-items > li")
    expect(rows).to_have_count(3)
    for title, tone, word in (
        ("Was due", "late", "Overdue"),
        ("Is due", "due", "Today"),
        ("Will be due", None, None),
    ):
        row = rows.filter(has_text=title)
        assert row.locator(".strip-holder").get_attribute("data-tone") == tone
        for candidate in ("Overdue", "Today"):
            expect(row.get_by_text(candidate)).to_have_count(int(candidate == word))


def test_forced_colors_keep_what_is_on_and_which_day_is_today(login_browser):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Forced colors")
    mobile.view(page, "Calendar")
    page.emulate_media(forced_colors="active")
    page.mouse.move(700, 5)
    today = page.locator("#month-grid button[aria-current]")
    if today.get_attribute("aria-pressed") != "true":
        today.click()
    page.locator("#schedule-month-toggle").focus()
    on = [today, page.locator("#schedule-month-toggle"), page.locator("#show-calendar")]
    off = [
        page.locator("#month-grid button:not([aria-current])").first,
        page.locator("#schedule-list"),
        page.locator("#show-today"),
    ]
    for pressed, other in zip(on, off, strict=True):
        assert css(pressed, "borderTopWidth") == "4px" and css(pressed, "borderTopStyle") == "solid"
        assert css(other, "borderTopWidth") != "4px"
    assert css(today, "outlineStyle") == "dashed"
    assert css(off[0], "outlineStyle") == "none"


def test_tab_order_follows_the_eye_in_the_rail_and_the_toolbar(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Order")
    created = api(
        page,
        f"/api/v2/workspaces/{workspace}/work",
        {"item": {"kind": "task", "title": "Wait for the key", "due_date": None}},
    )
    for target in ("active", "blocked"):
        move = {"expected_version": created["version"], "target": target}
        path = f"/api/v2/workspaces/{workspace}/work/{created['id']}/transitions"
        created = api(page, path, move)

    def reading_order(selector):
        """The names in document order, and again sorted as they are read on screen."""
        return page.locator(selector).evaluate_all(
            """found => {
                const shown = found.filter(e => e.checkVisibility()).map(e => {
                    const box = e.getBoundingClientRect();
                    return {name: e.id, x: box.x, y: Math.round(box.y / 20)};
                });
                const read = [...shown].sort((a, b) => a.y - b.y || a.x - b.x);
                return [shown.map(e => e.name), read.map(e => e.name)];
            }"""
        )

    for width in (1440, 768, 390):
        page.set_viewport_size({"width": width, "height": 900})
        for view, names in (
            ("Work items", ["new-task", "new-event"]),
            ("Today", ["new-task", "open-blocked-tasks"]),
        ):
            mobile.view(page, view)
            for name in names:
                expect(page.locator("#" + name)).to_be_visible()
            document, read = reading_order(".work-create button")
            assert document == read == names, (width, view)

    page.set_viewport_size({"width": 1440, "height": 900})
    # The button moves with the rail, and keyboard focus stays on it.
    toggle = page.locator("#toggle-rail")
    # After a resize the page moves it into the rail one frame later; hidden, it takes no focus.
    expect(toggle).to_be_visible()
    toggle.focus()
    page.keyboard.press("Tab")
    expect(page.locator("#workspace-select")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(toggle).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#app-sidebar")).to_be_hidden()
    expect(toggle).to_be_focused()
    expect(toggle).to_be_in_viewport()
    page.keyboard.press("Enter")
    expect(page.locator("#app-sidebar")).to_be_visible()
    expect(toggle).to_be_focused()

    # A quiet button that stands alone lines up with the page, not 10 px in.
    mobile.view(page, "Today")
    page.evaluate("() => { document.querySelector('#new-task').hidden = true }")
    page.set_viewport_size({"width": 390, "height": 844})
    quiet, head = (
        page.locator(s).bounding_box()["x"] for s in ("#open-blocked-tasks", ".work-create")
    )
    assert abs(quiet - head) < 1
