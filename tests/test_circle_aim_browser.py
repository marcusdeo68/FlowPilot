"""A press on a circle completes the task that stood there, or nothing (0142), whatever moved it."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_one_click_complete_browser import center, slow_requests, statuses, undo_button
from test_task_checklist_browser import api
from test_task_reopen_browser import move, row, task

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

TITLES = [f"T{n}" for n in range(1, 9)]
# SAME_PRESS_MS and LOOK_MS in workspace.js, with room for a busy machine.
SETTLED = 800
AT = """([x, y]) => document.elementFromPoint(x, y)?.closest('#work-items .row-action')
    ?.parentElement.querySelector('summary strong').textContent"""


def count_rows(page, count):
    page.wait_for_function(
        "n => document.querySelectorAll('#work-items > li').length === n", arg=count
    )


def open_list(page, origin, provider, name, width=1440, view="Today"):
    page.set_viewport_size({"width": 1440, "height": 1500})
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    today = page.evaluate("() => localDate()")
    for title in reversed(TITLES):
        api(page, f"/api/v2/workspaces/{workspace}/work", task(title, today))
    page.set_viewport_size({"width": width, "height": 1500})
    page.reload()
    lb.wait_for_workspace_list(page)
    if view == "Today":
        mobile.view(page, view)
    count_rows(page, len(TITLES))
    return workspace


def dot(page, title):
    return center(row(page, title).locator(".row-action"))


def found(page, workspace, title):
    items = api(page, f"/api/v2/workspaces/{workspace}/work-page?limit=50", method="GET")["items"]
    return next(item for item in items if item["data"]["title"] == title)


def completed(page, workspace):
    return {title for title, status in statuses(page, workspace).items() if status == "completed"}


def reminders_on(page):
    page.evaluate("document.querySelector('#toggle-reminders').click()")
    page.locator("#reminder-popup").wait_for()


# What moves the rows. Each returns (get ready, move, tasks the mover itself completes).


def reminders_appear(page, workspace):
    # Only one is left, so that the rows move by less than the list is long.
    reminders_on(page)
    while page.locator("#reminder-items > li").count() > 1:
        page.get_by_role("button", name="Dismiss T").first.click()
    page.evaluate("document.querySelector('#toggle-reminders').click()")
    page.locator("#reminder-popup").wait_for(state="hidden")
    return lambda: reminders_on(page), set()


def reminders_shrink(page, workspace):
    reminders_on(page)
    # The panel lists only a few, so finish enough of them elsewhere.
    for title in ("T1", "T2", "T7", "T8"):
        move(page, workspace, found(page, workspace, title), "completed")

    def check_again():
        reminders = page.locator("#reminder-items > li")
        before = reminders.count()
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function(
            "n => document.querySelectorAll('#reminder-items > li').length < n", arg=before
        )

    return check_again, {"T1", "T2", "T7", "T8"}


def undo_after_the_row_left(page, workspace):
    page.wait_for_timeout(SETTLED)
    page.mouse.click(*dot(page, "T1"))
    count_rows(page, 7)

    def undo():
        undo_button(page).click()
        count_rows(page, 8)

    return undo, set()


def complete_in_the_details(page, workspace):
    def complete():
        lb.open_more_actions(row(page, "T1"))
        row(page, "T1").get_by_role("button", name="Complete task", exact=True).click()
        count_rows(page, 7)

    return complete, {"T1"}


def new_task(page, workspace):
    def save():
        page.locator("#new-task").click()
        page.locator("#task-title").fill("New one")
        page.locator("#save-task").click()
        count_rows(page, 9)

    return save, set()


def delete_a_task(page, workspace):
    move(page, workspace, found(page, workspace, "T1"), "canceled")
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("")
    page.locator('#work-items > [data-status="canceled"]').wait_for()
    lb.open_entry(row(page, "T1"))
    lb.open_more_actions(row(page, "T1"))
    row(page, "T1").get_by_role("button", name="Delete permanently\u2026", exact=True).click()

    def confirm():
        page.get_by_role("button", name="Delete task", exact=True).click()
        count_rows(page, 7)

    return confirm, set()


def filter_change(page, workspace):
    for title in ("T1", "T2"):
        move(page, workspace, found(page, workspace, title), "active")
    lb.open_work_tools(page)

    def choose():
        page.get_by_label("Task status", exact=True).select_option("open")
        count_rows(page, 6)

    return choose, set()


def invitation_notice(page, workspace):
    show = "document.querySelector('#invitation-notice').hidden = false"
    return lambda: page.evaluate(show), set()


def anything_above(page, workspace):
    """No cause the page knows of, such as a font that loads late."""
    push = "document.querySelector('#work-panel').style.paddingTop = '80px'"
    return lambda: page.evaluate(push), set()


def shorter_page(page, workspace):
    """The browser scrolls back by itself when the page gets shorter."""
    page.evaluate("document.body.style.paddingBottom = '3000px'")
    page.evaluate("scrollTo(0, 120)")
    end = "document.body.style.paddingBottom = '0'; scrollTo(0, 0)"
    return lambda: page.evaluate(end), set()


MOVERS = {
    reminders_appear: "Today",
    reminders_shrink: "Today",
    undo_after_the_row_left: "Today",
    complete_in_the_details: "Today",
    new_task: "Work items",
    delete_a_task: "Work items",
    filter_change: "Work items",
    invitation_notice: "Today",
    anything_above: "Today",
    shorter_page: "Today",
}


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("mover", MOVERS, ids=lambda mover: mover.__name__)
def test_a_press_after_a_move_never_completes_a_neighbor(login_browser, mover, width):
    page, _, origin, provider, _, _ = login_browser
    workspace = open_list(page, origin, provider, "Aim", width, MOVERS[mover])
    go, already = mover(page, workspace)
    page.wait_for_timeout(SETTLED)
    # Below the middle: a deleted row and its message move the others by half a row only.
    spots = {t: (x, y + 16) for t in ("T3", "T4", "T5", "T6") for x, y in [dot(page, t)]}
    go()
    page.wait_for_timeout(60)
    now = {title: page.evaluate(AT, list(spot)) for title, spot in spots.items()}
    moved = {title: there for title, there in now.items() if there != title}
    if mover is not invitation_notice or width == 390:
        # The mover really put other tasks, or nothing, under the old places.
        assert moved, now
    for title in moved:
        page.mouse.click(*spots[title])
    page.wait_for_timeout(SETTLED)
    assert completed(page, workspace) == already, now
    assert page.locator(".work-entry[open]").count() == 0
    if not moved:
        page.mouse.click(*spots["T4"])
        page.wait_for_timeout(SETTLED)
        assert completed(page, workspace) == {"T4"}
        return
    # Once the rows have stood still, a press means what it shows.
    there = next((title for title in now.values() if title), None)
    if there:
        page.mouse.click(*dot(page, there))
        page.wait_for_timeout(SETTLED)
        assert completed(page, workspace) == already | {there}


@pytest.mark.parametrize("cadence", [2000, 2200, 2400, 2600])
def test_a_steady_careful_pace_loses_nothing(login_browser, cadence):
    """They look, set off, and press 300 ms later where the circle was."""
    page, _, origin, provider, _, _ = login_browser
    workspace = open_list(page, origin, provider, "Steady")
    page.wait_for_timeout(SETTLED)
    slow_requests(page, 150)
    for title in TITLES[:5]:
        spot = dot(page, title)
        page.wait_for_timeout(300)
        page.mouse.click(*spot)
        page.wait_for_timeout(cadence - 300)
    page.wait_for_timeout(SETTLED)
    slow_requests(page, 0)
    assert completed(page, workspace) == set(TITLES[:5])


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["414"]], ids=["414"])
def test_fingers_and_reminders(login_browser, login_browser_context):
    """Ticking by touch while the reminders above the list change size."""
    page, _, origin, provider, _, _ = login_browser
    workspace = open_list(page, origin, provider, "Touch", 414)
    reminders_on(page)
    page.wait_for_timeout(SETTLED)
    spots = {title: dot(page, title) for title in TITLES}
    page.touchscreen.tap(*spots["T1"])
    page.wait_for_timeout(SETTLED)
    # The panel shrinks although it should wait; the next tap comes at once.
    page.evaluate("document.querySelector('#reminder-popup').hidden = true")
    page.wait_for_timeout(60)
    page.touchscreen.tap(*spots["T2"])
    page.wait_for_timeout(SETTLED)
    assert completed(page, workspace) == {"T1"}
    page.touchscreen.tap(*dot(page, "T2"))
    page.wait_for_timeout(SETTLED)
    assert completed(page, workspace) == {"T1", "T2"}


def test_reminders_wait_while_finished_rows_are_held(login_browser):
    page, _, origin, provider, _, _ = login_browser
    workspace = open_list(page, origin, provider, "Calm reminders")
    reminders_on(page)
    page.wait_for_timeout(SETTLED)
    before = dot(page, "T5")
    for title in TITLES[:4]:
        page.mouse.click(*dot(page, title))
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(600)
        assert dot(page, "T5") == before
    assert completed(page, workspace) == set(TITLES[:4])
    # After the pause both the list and the panel catch up.
    count_rows(page, 4)
    page.wait_for_function("() => document.querySelectorAll('#reminder-items > li').length < 5")


def test_scrolling_is_no_movement_and_a_reload_keeps_the_rows(login_browser):
    page, _, origin, provider, _, _ = login_browser
    workspace = open_list(page, origin, provider, "Scroll")
    page.set_viewport_size({"width": 1440, "height": 420})
    page.wait_for_timeout(SETTLED)
    x, _ = dot(page, "T5")
    page.mouse.move(x + 300, 300)
    page.mouse.wheel(0, 150)
    page.wait_for_function("() => scrollY > 100")
    page.wait_for_timeout(250)
    # Scrolled by the person a moment ago, so this press counts.
    page.mouse.click(*dot(page, "T5"))
    page.wait_for_timeout(300)
    assert completed(page, workspace) == {"T5"}
    # While the list asks for its rows again they stay, and a press on them counts.
    page.set_viewport_size({"width": 1440, "height": 1500})
    held = []
    page.route("**/work-due?*", lambda route: held.append(route), times=1)
    with page.expect_request("**/work-due?*"):
        pass
    count_rows(page, 8)
    page.mouse.click(*dot(page, "T6"))
    page.wait_for_timeout(300)
    held[0].continue_()
    page.wait_for_timeout(300)
    count_rows(page, 8)
    assert completed(page, workspace) == {"T5", "T6"}
    count_rows(page, 6)


@pytest.mark.parametrize("status", [403, 503])
def test_a_refused_reload_still_clears_the_rows(login_browser, status):
    page, _, origin, provider, _, _ = login_browser
    open_list(page, origin, provider, "Refused")
    page.wait_for_timeout(SETTLED)
    page.route("**/work-due?*", lambda route: route.fulfill(status=status), times=1)
    page.mouse.click(*dot(page, "T1"))
    page.get_by_text("Completed: T1", exact=False).wait_for()
    count_rows(page, 0)


def test_the_message_is_said_once_and_comes_back_after_the_editor(login_browser):
    page, _, origin, provider, _, _ = login_browser
    open_list(page, origin, provider, "Said once")
    page.wait_for_timeout(SETTLED)
    page.evaluate(
        """() => { window.said = []; const p = document.querySelector('#task-feedback');
        new MutationObserver(() => said.push(p.textContent)).observe(p, {childList: true}); }"""
    )
    page.mouse.click(*dot(page, "T1"))
    count_rows(page, 7)
    page.wait_for_timeout(300)
    assert page.evaluate("said") == ["Updating task\u2026", "Completed: T1"]
    page.locator("#new-task").click()
    page.locator("#cancel-task").click()
    assert page.locator("#task-feedback").text_content() == "Completed: T1"
    assert undo_button(page).is_enabled()
    page.locator("#task-notice.floating").wait_for()
