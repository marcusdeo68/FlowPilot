"""The circle completes a task in Chromium (0142): one press, one change, with Undo beside it."""

from datetime import date, timedelta

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api
from test_task_reopen_browser import DETACHED, move, row, seeded, task
from test_week_agenda_browser import open_week
from test_work_cards_browser import css, token

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

# SAME_PRESS_MS in workspace.js, with room for a busy machine.
SETTLED = 700


def circle(page, title, verb="Complete task"):
    return page.get_by_role("button", name=f"{verb}: {title}", exact=True)


def press(target, touch=False):
    """Press a circle as a person does, after it has stood still for a moment."""
    page = target.page
    page.wait_for_timeout(SETTLED)
    before = page.evaluate("scrollY")
    target.scroll_into_view_if_needed()
    if page.evaluate("scrollY") != before:
        page.wait_for_timeout(SETTLED)
    target.tap() if touch else target.click()


def undo_button(page):
    return page.get_by_role("button", name="Undo completion", exact=True)


def record_moves(page):
    """Collect the target of every status change the page sends."""
    moves = []
    page.on(
        "request",
        lambda r: (
            moves.append(r.post_data_json["target"]) if r.url.endswith("/transitions") else None
        ),
    )
    return moves


def today_tasks(page, origin, provider, name, titles):
    """Open Today with these tasks due today, in this order."""
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    today = page.evaluate("() => localDate()")
    # Today lists the newest first within a day.
    for title in reversed(titles):
        api(page, f"/api/v2/workspaces/{workspace}/work", task(title, today))
    page.reload()
    lb.wait_for_workspace_list(page)
    if page.locator("#show-today").is_hidden():
        lb.open_navigation(page)
    page.get_by_role("button", name="Today", exact=True).click()
    wait_for_titles(page, titles)
    # A person needs a moment to aim; the page ignores presses on rows that have just come.
    page.wait_for_timeout(SETTLED)
    return workspace


def wait_for_titles(page, titles):
    from playwright.sync_api import expect

    expect(page.locator("#work-items .work-entry > summary strong")).to_have_text(titles)


def center(locator):
    box = locator.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def slow_requests(page, delay):
    """Delay every request in the page, without blocking the mouse."""
    page.evaluate(
        """delay => {
            const real = window.realFetch ??= window.fetch;
            window.fetch = async (...args) => {
                await new Promise(resolve => setTimeout(resolve, delay));
                return real(...args);
            };
        }""",
        delay,
    )


def statuses(page, workspace):
    items = api(page, f"/api/v2/workspaces/{workspace}/work-page?limit=100", method="GET")["items"]
    return {item["data"]["title"]: item["data"]["status"] for item in items}


def test_circle_completes_an_open_task_and_undo_restores_it(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    today_tasks(page, origin, provider, "One click", ["Water plants", "Post letter"])
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as done:
        press(circle(page, "Water plants"))
    assert done.value.status == 200
    assert done.value.request.post_data_json == {"expected_version": 1, "target": "completed"}
    wait_for_titles(page, ["Post letter"])
    feedback, undo = page.locator("#task-feedback"), undo_button(page)
    expect(feedback).to_have_text("Completed: Water plants")
    expect(undo).to_be_focused()
    # Undo sits beside the message, on the same line.
    message, button = feedback.bounding_box(), undo.bounding_box()
    assert button["x"] >= message["x"] + message["width"]
    assert button["y"] <= message["y"] + message["height"] / 2 <= button["y"] + button["height"]
    # No details panel opened.
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    with page.expect_response(lambda r: r.url.endswith("/transitions")) as reopened:
        undo.click()
    assert reopened.value.request.post_data_json == {"expected_version": 2, "target": "open"}
    wait_for_titles(page, ["Water plants", "Post letter"])
    expect(feedback).to_have_text("Task reopened.")
    expect(undo).to_be_hidden()
    # On its title, with the details still shut: a reload never focuses a circle by itself.
    expect(row(page, "Water plants").locator("summary").first).to_be_focused()
    expect(page.locator(".work-entry[open]")).to_have_count(0)


def test_circle_by_status_and_start_in_the_details(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (_, stuck, _) = seeded(
        page,
        origin,
        provider,
        "Circle by status",
        task("Open chore"),
        task("Stuck chore"),
        task("Finished chore"),
        any_status=True,
    )
    started = move(page, workspace, stuck, "active")
    move(page, workspace, started, "blocked")
    page.reload()
    lb.wait_for_workspace_list(page)
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("")
    sent = record_moves(page)

    # Blocked: the circle resumes, says so, and keeps the details shut.
    stuck_row = row(page, "Stuck chore")
    press(circle(page, "Stuck chore", "Resume"))
    expect(stuck_row.locator(".row-status")).to_have_text("active")
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    expect(circle(page, "Stuck chore")).to_be_focused()
    page.wait_for_timeout(SETTLED)

    # Active: the circle completes. Any status keeps the row, which has no circle button now.
    press(circle(page, "Stuck chore"))
    expect(stuck_row.locator(".row-status")).to_have_text("completed")
    expect(page.locator("#task-feedback")).to_have_text("Completed: Stuck chore")
    expect(stuck_row.locator(".row-action")).to_have_count(0)
    expect(undo_button(page)).to_be_focused()
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    assert sent == ["active", "completed"]

    # Open: Start task is still in the details, first, with Complete task after it.
    chore = row(page, "Open chore")
    lb.open_more_actions(chore)
    expect(chore.locator(".status-actions button")).to_have_text(["Start task", "Complete task"])
    chore.get_by_role("button", name="Start task", exact=True).click()
    expect(chore.locator(".row-status")).to_have_text("active")
    assert sent == ["active", "completed", "active"]

    # The details can complete an open task as well.
    finished = row(page, "Finished chore")
    lb.open_more_actions(finished)
    finished.get_by_role("button", name="Complete task", exact=True).click()
    expect(finished.locator(".row-status")).to_have_text("completed")
    expect(page.locator("#task-feedback")).to_have_text("Completed: Finished chore")


def test_message_names_the_task_and_what_comes_next(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(
        page,
        origin,
        provider,
        "Named messages",
        task("Is the rent paid?", "2026-01-31", {"unit": "monthly", "interval": 1}),
        task("Fold <b>laundry</b>"),
    )
    feedback = page.locator("#task-feedback")
    press(circle(page, "Is the rent paid?"))
    expect(feedback).to_have_text(
        "Completed: Is the rent paid? The next one is due 2026-02-28.",
    )
    expect(row(page, "Due 2026-02-28")).to_have_count(1)
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    # Undo of a repeating task keeps the 0066 rule: the series stays on the next occurrence.
    undo_button(page).click()
    expect(feedback).to_have_text(DETACHED)
    first = row(page, "Due 2026-01-31")
    expect(first).not_to_contain_text("Repeats")
    expect(first.locator("summary").first).to_be_focused()
    expect(row(page, "Due 2026-02-28")).to_contain_text("Repeats monthly")
    page.wait_for_timeout(SETTLED)
    # The default list hides finished work, so the message also says where it went.
    press(circle(page, "Fold <b>laundry</b>"))
    expect(feedback).to_have_text(
        "Completed: Fold <b>laundry</b>. To see it, choose Any status or Completed in Task status."
    )


# Accidental second presses -------------------------------------------------------


@pytest.mark.parametrize(
    ("delay", "gaps"),
    # Slow: the answer comes after about 300 ms, just before an impatient second click.
    [(0, (0, 50, 120, 200, 300, 400)), (250, (0, 300, 600, 700, 800, 900))],
    ids=["fast", "slow"],
)
def test_second_click_in_the_same_place_changes_nothing(login_browser, delay, gaps):
    """Real clicks at several gaps, one completion each, on the held row or while it saves."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    titles = [f"Chore {n}" for n in range(1, 9)]
    workspace = today_tasks(page, origin, provider, "Double click", titles)
    slow_requests(page, delay)
    sent = record_moves(page)
    for gap in gaps:
        x, y = center(circle(page, titles[0]))
        page.mouse.click(x, y)
        page.wait_for_timeout(gap)
        page.mouse.click(x, y)
        done, *titles = titles
        wait_for_titles(page, titles)
        expect(page.locator("#task-feedback")).to_have_text(f"Completed: {done}")
        page.wait_for_timeout(SETTLED)
        # The gap closed after the pause, so the next row is there now; it was not pressed.
        assert sent == ["completed"], (gap, sent)
        sent.clear()
        wait_for_titles(page, titles)
        expect(page.locator(".work-entry[open]")).to_have_count(0)
    found = statuses(page, workspace)
    assert sorted(found.values()) == ["completed"] * 6 + ["open"] * 2
    # Waiting for the list, then pressing the same place again, is a new completion.
    page.mouse.click(x, y - 1)
    wait_for_titles(page, titles[1:])
    assert sent == ["completed"]


@pytest.mark.parametrize("cadence", [300, 600, 800])
def test_ticking_down_the_list_completes_what_was_aimed_at(login_browser, cadence):
    """Press where each circle was first drawn, at a steady pace, whatever the network does."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    titles = [f"T{n:02d}" for n in range(1, 15)]
    workspace = today_tasks(page, origin, provider, "Steady pace", titles)
    sent = record_moves(page)
    for delay in (0, 100, 250):
        slow_requests(page, delay)
        spots = [center(circle(page, title)) for title in titles[:4]]
        for spot in spots:
            page.mouse.click(*spot)
            page.wait_for_timeout(cadence)
        expect(page.locator("#task-feedback")).to_have_text(f"Completed: {titles[3]}")
        slow_requests(page, 0)
        assert sent == ["completed"] * 4, delay
        found = statuses(page, workspace)
        assert [title for title in titles if found[title] == "completed"] == titles[:4], delay
        sent.clear()
        titles = titles[4:]
        wait_for_titles(page, titles)
        page.wait_for_timeout(SETTLED)


def test_circles_work_while_earlier_ones_still_save(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    titles = [f"T{n}" for n in range(1, 7)]
    workspace = today_tasks(page, origin, provider, "Slow answers", titles)
    sent = record_moves(page)
    spots = [center(circle(page, title)) for title in titles[:4]]
    slow_requests(page, 1200)
    for spot in spots:
        page.mouse.click(*spot)
        page.wait_for_timeout(150)
    # All four were pressed before the first answer.
    expect(page.locator(".row-action[data-saving]")).to_have_count(4)
    assert sent == []
    expect(page.locator("#task-feedback")).to_have_text("Completed: T4")
    slow_requests(page, 0)
    expect(undo_button(page)).to_be_focused()
    assert sent == ["completed"] * 4
    # Undo covers the last one.
    page.wait_for_timeout(SETTLED)
    undo_button(page).click()
    expect(page.locator("#task-feedback")).to_have_text("Task reopened.")
    wait_for_titles(page, ["T4", "T5", "T6"])
    found = statuses(page, workspace)
    assert [title for title in titles if found[title] == "completed"] == ["T1", "T2", "T3"]


def test_completed_rows_stay_until_a_pause(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    titles = ["First", "Second", "Third", "Fourth"]
    today_tasks(page, origin, provider, "Held rows", titles)
    sent = record_moves(page)
    places = [center(circle(page, title)) for title in titles]
    page.mouse.click(*places[1])
    second = row(page, "Second")
    expect(second.locator(".row-status")).to_have_text("completed")
    expect(page.locator("#task-feedback")).to_have_text("Completed: Second")
    expect(undo_button(page)).to_be_visible()
    # Nothing moved, neither for the row nor for the message.
    assert [center(circle(page, t)) for t in ("First", "Third", "Fourth")] == [
        places[0],
        places[2],
        places[3],
    ]
    # The held row has a mark, not a button: pressing it does nothing.
    expect(second.locator(".row-action")).to_have_count(0)
    page.mouse.click(*places[1])
    # Someone reading a task keeps the list still for as long as its details are open.
    lb.open_entry(row(page, "Fourth"))
    page.wait_for_timeout(3000)
    wait_for_titles(page, titles)
    page.keyboard.press("Escape")
    expect(row(page, "Fourth").locator("summary").first).to_be_focused()
    wait_for_titles(page, ["First", "Third", "Fourth"])
    # The list closed the gap by itself: focus, message and Undo are as they were.
    expect(row(page, "Fourth").locator("summary").first).to_be_focused()
    expect(page.locator("#task-feedback")).to_have_text("Completed: Second")
    expect(undo_button(page)).to_be_enabled()
    page.wait_for_timeout(SETTLED)
    # A click that was on its way when the gap closed was aimed at the row before.
    press(circle(page, "First"))
    page.wait_for_function("() => document.querySelectorAll('#work-items > li').length === 2")
    page.mouse.click(*places[0])
    page.wait_for_timeout(SETTLED)
    assert sent == ["completed", "completed"]
    page.mouse.click(*places[0])
    expect(row(page, "Third").locator(".row-status")).to_have_text("completed")
    assert sent == ["completed"] * 3


def tops(page):
    """Where each strip starts and ends, to the pixel."""
    return page.locator("#work-items > li").evaluate_all(
        "rows => rows.map(r => r.getBoundingClientRect()).map(b => [b.top, b.bottom])"
    )


@pytest.mark.parametrize("width", [1440, 768, 390])
def test_finished_strips_keep_the_board_still(login_browser, width):
    """Late strips slide back into line, and no title length lets a strip grow or shrink."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Still board")
    day = date.fromisoformat(page.evaluate("() => localDate()"))
    # Every length around one and two lines; the first four are late, the fifth is due today.
    titles = [f"{n:02d} " + "task " * (3 + n) for n in range(16)]
    for n, title in enumerate(titles):
        due = str(day - timedelta(days=9 - n)) if n < 4 else str(day)
        api(page, f"/api/v2/workspaces/{workspace}/work", task(title.strip(), due))
    page.set_viewport_size({"width": width, "height": 1700})
    page.reload()
    lb.wait_for_workspace_list(page)
    mobile.view(page, "Today")
    rows = page.locator("#work-items > li")
    expect(rows).to_have_count(16)
    page.wait_for_timeout(SETTLED)
    before = tops(page)
    spots = [center(button) for button in page.locator(".row-action").all()]
    colors = {name: token(page, f"--fp-{name}") for name in ("late", "due", "done")}
    assert css(page.locator(".row-action").nth(4), "backgroundColor") == colors["due"]
    sent = record_moves(page)
    left = rows.last.bounding_box()["x"]
    assert rows.first.bounding_box()["x"] > left
    # A double click on a late strip: the second half lands on its title, which slid under it.
    page.mouse.dblclick(*spots[0])
    first = rows.first
    expect(first.locator(".row-status")).to_have_text("completed")
    page.mouse.click(*spots[0])
    for spot in spots[1:]:
        page.mouse.click(*spot)
        page.wait_for_timeout(60)
    expect(page.locator('#work-items > [data-status="completed"]')).to_have_count(16)
    assert tops(page) == before
    # Kept by the layout, not by cutting words off.
    cut = "es => es.filter(e => e.scrollHeight > e.clientHeight).map(e => e.textContent)"
    assert page.locator(".work-entry").evaluate_all(cut) == []
    assert sent == ["completed"] * 16
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    for done in (first, rows.nth(4), rows.last):
        assert done.bounding_box()["x"] == left
        assert css(done.locator(".row-symbol"), "backgroundColor") == colors["done"]
        assert css(done.locator("strong").first, "textDecorationLine") == "line-through"
    mobile.assert_no_overflow(page, "held strips", width)


@pytest.mark.parametrize("width", [1440, 768, 390])
def test_the_message_is_readable_and_covers_no_control(login_browser, width):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.set_viewport_size({"width": width, "height": 900})
    today_tasks(page, origin, provider, "Message", ["Alpha", "Beta", "Gamma"])
    press(circle(page, "Alpha"))
    undo, notice = undo_button(page), page.locator("#task-notice.floating")
    expect(undo).to_be_visible()
    box, button = notice.bounding_box(), undo.bounding_box()
    assert button["height"] >= 44 and button["width"] >= 44
    assert box["x"] >= 0 and box["x"] + box["width"] <= width and box["y"] + box["height"] <= 900
    if width > 640:
        # Settings and Sign out are at the foot of the rail.
        rail = page.locator("#app-sidebar").bounding_box()
        assert box["x"] >= rail["x"] + rail["width"]
    if width == 1440:
        # The details panel takes the right side; Undo stays clear of it.
        lb.open_entry(row(page, "Beta"))
        panel = page.locator(".work-entry[open] .entry-inspector").bounding_box()
        box = notice.bounding_box()
        assert box["x"] + box["width"] <= panel["x"]
        page.keyboard.press("Escape")
    # The rows are drawn again after the pause; axe must not read them while that happens.
    wait_for_titles(page, ["Beta", "Gamma"])
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        for palette in ("", "coastal", "lavender", "sand"):
            page.evaluate("p => { document.documentElement.dataset.palette = p; }", palette)
            assert css(notice, "backgroundColor") == token(page, "--fp-header-bg")
            message = page.locator("#task-feedback")
            assert css(message, "color") == token(page, "--fp-header-text")
            assert css(undo, "color") == token(page, "--fp-header-text")
            assert css(undo, "backgroundColor") == token(page, "--fp-header-raised")
        mobile.check(page, f"message, {scheme}", width)
    page.emulate_media(forced_colors="active")
    assert css(notice, "borderTopStyle") == css(undo, "borderTopStyle") == "solid"
    undo.click()
    expect(page.locator("#task-feedback")).to_have_text("Task reopened.")


def test_held_rows_by_filter_group_and_load_more(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Held filters")
    names = [f"Item {n:02d}" for n in range(25)]
    lb.seed_browser_work(page, workspace, names)
    page.reload()
    lb.wait_for_workspace_list(page)
    rows = page.locator("#work-items > li")
    expect(rows).to_have_count(20)
    # Newest first, so the last row is the one the next page continues from.
    press(circle(page, "Item 05"))
    expect(row(page, "Item 05").locator(".row-status")).to_have_text("completed")
    page.get_by_role("button", name="Load more", exact=True).click()
    expect(rows).to_have_count(24)
    expect(row(page, "Item 05")).to_have_count(0)
    expect(undo_button(page)).to_be_visible()

    # Grouped by status, a completed row changes group only after the pause.
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("")
    expect(rows).to_have_count(20)
    page.locator("#work-group").select_option("status")
    first = page.locator(".row-action").first
    place = center(first)
    label = first.get_attribute("aria-label").removeprefix("Complete task: ")
    press(first)
    expect(row(page, label).locator(".row-status")).to_have_text("completed")
    assert center(row(page, label).locator(".row-symbol")) == place
    # Groups follow the list's order, so this row now leads the completed group.
    expect(row(page, label).locator(".group-label")).to_have_text("completed (2)")

    # Choosing a view ends the hold at once, and no late reload disturbs the new list.
    page.get_by_role("combobox", name="Work view").select_option("events")
    expect(undo_button(page)).to_be_hidden()
    expect(page.get_by_text("No events yet.", exact=True)).to_be_visible()
    lists = []
    page.on("request", lambda r: lists.append(r.url) if "/work-page" in r.url else None)
    page.wait_for_timeout(2500)
    assert lists == []


@pytest.mark.parametrize("leave", ["week", "workspace"])
def test_leaving_the_list_ends_the_hold(login_browser, leave):
    """Neither a late answer nor the postponed reload touches what the person opened next."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    other = lb.create_workspace_in_browser(page, origin, "Elsewhere")
    api(page, f"/api/v2/workspaces/{other}/work", task("Other chore"))
    workspace = lb.create_workspace_in_browser(page, origin, "Held here")
    for title in ("Beta", "Alpha"):
        api(page, f"/api/v2/workspaces/{workspace}/work", task(title))
    page.reload()
    wait_for_titles(page, ["Alpha", "Beta"])
    press(circle(page, "Alpha"))
    expect(row(page, "Alpha").locator(".row-status")).to_have_text("completed")
    slow_requests(page, 600)
    press(circle(page, "Beta"))
    if leave == "week":
        open_week(page)
        expect(page.locator("#schedule-week")).to_be_visible()
    else:
        page.get_by_label("Workspace", exact=True).select_option(other)
        wait_for_titles(page, ["Other chore"])
    page.wait_for_timeout(3000)
    expect(undo_button(page)).to_be_hidden()
    expect(page.locator("#task-feedback")).to_have_text("")
    expect(page.locator("#task-notice.floating")).to_have_count(0)
    if leave == "week":
        expect(page.locator("#work-items > li")).to_have_count(0)
    else:
        wait_for_titles(page, ["Other chore"])
        expect(circle(page, "Other chore")).to_be_enabled()
    slow_requests(page, 0)
    assert statuses(page, workspace) == {"Alpha": "completed", "Beta": "completed"}


def test_repeating_task_undone_while_held_and_a_failed_reload(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(
        page,
        origin,
        provider,
        "Held repeat",
        task("Pay rent", "2026-01-31", {"unit": "monthly", "interval": 1}),
        task("Sweep"),
    )
    wait_for_titles(page, ["Sweep", "Pay rent"])
    feedback = page.locator("#task-feedback")
    press(circle(page, "Pay rent"))
    expect(feedback).to_have_text("Completed: Pay rent. The next one is due 2026-02-28.")
    page.wait_for_timeout(SETTLED)
    undo_button(page).click()
    expect(feedback).to_have_text(DETACHED)
    # Reopened in its place; the next occurrence joins the list after the pause.
    wait_for_titles(page, ["Sweep", "Pay rent"])
    expect(circle(page, "Pay rent")).to_be_focused()
    wait_for_titles(page, ["Pay rent", "Sweep", "Pay rent"])
    expect(row(page, "Due 2026-02-28")).to_contain_text("Repeats monthly")
    expect(row(page, "Due 2026-01-31").locator(".row-action")).to_be_focused()
    expect(feedback).to_have_text(DETACHED)
    page.wait_for_timeout(SETTLED)

    # The reload after the pause can fail: say so, and offer Retry.
    page.route("**/work-page*", lambda route: route.fulfill(status=503), times=1)
    press(circle(page, "Sweep"))
    expect(page.get_by_text("Could not load work items.", exact=True)).to_be_visible()
    expect(feedback).to_contain_text("Completed: Sweep.")
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_focused()
    retry.click()
    wait_for_titles(page, ["Pay rent", "Pay rent"])


def test_one_refusal_among_quick_presses(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, (one, two) = seeded(
        page, origin, provider, "Mixed answers", task("Passes"), task("Conflicts")
    )
    # The page shows version 1 of both; one of them then changes elsewhere.
    wait_for_titles(page, ["Conflicts", "Passes"])
    move(page, workspace, two, "active")
    slow_requests(page, 300)
    page.wait_for_timeout(SETTLED)
    # Pressed by place, so the second press does not wait for the first answer.
    for place in [center(circle(page, title)) for title in ("Passes", "Conflicts")]:
        page.mouse.click(*place)
    expect(page.locator("#task-feedback")).to_have_text(
        "This task changed. Refresh the work list to see its current status."
    )
    expect(row(page, "Passes").locator(".row-status")).to_have_text("completed")
    expect(row(page, "Conflicts").locator(".row-status")).to_have_text("open")
    expect(undo_button(page)).to_be_hidden()
    page.wait_for_timeout(2500)
    # The rows wait for the refresh the message names.
    expect(page.locator("#work-items > li")).to_have_count(2)
    page.get_by_role("button", name="Retry work list", exact=True).click()
    wait_for_titles(page, ["Conflicts"])
    expect(row(page, "Conflicts").locator(".row-status")).to_have_text("active")


def test_other_controls_work_while_a_completion_saves(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    today_tasks(page, origin, provider, "Sign out meanwhile", ["Alpha", "Beta"])
    slow_requests(page, 1500)
    circle(page, "Alpha").focus()
    page.keyboard.press("Enter")
    sign_out = page.get_by_role("button", name="Sign out", exact=True)
    sign_out.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#work-items > li")).to_have_count(0)
    expect(sign_out).to_be_hidden()
    page.wait_for_timeout(2500)
    expect(undo_button(page)).to_be_hidden()


def test_observer_sees_no_circle(login_browser, pg):
    from playwright.sync_api import expect
    from sqlalchemy import text

    page, _, origin, provider, _, _ = login_browser
    workspace, (plan,) = seeded(page, origin, provider, "Observer rows", task("Read the plan"))
    expect(circle(page, "Read the plan")).to_be_visible()
    api(page, f"/api/v2/workspaces/{workspace}/work/{plan['id']}/share", {"expected_version": 1})
    with pg[0].begin() as connection:
        connection.execute(
            text("UPDATE memberships SET role='observer' WHERE workspace_id=CAST(:ws AS uuid)"),
            {"ws": workspace},
        )
    page.reload()
    lb.wait_for_workspace_list(page)
    expect(row(page, "Read the plan")).to_be_visible()
    expect(page.locator(".row-action")).to_have_count(0)
    expect(row(page, "Read the plan").locator(".row-symbol")).to_have_count(1)


def test_double_click_on_undo_or_a_blocked_circle_acts_once(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = today_tasks(page, origin, provider, "Undo twice", ["Alpha", "Beta"])
    sent = record_moves(page)
    for gap, closed in ((0, True), (120, True), (300, True), (0, False), (200, False)):
        press(circle(page, "Alpha"))
        if closed:
            wait_for_titles(page, ["Beta"])
        else:
            expect(undo_button(page)).to_be_focused()
        x, y = center(undo_button(page))
        page.mouse.click(x, y)
        page.wait_for_timeout(gap)
        page.mouse.click(x, y)
        wait_for_titles(page, ["Alpha", "Beta"])
        page.wait_for_timeout(SETTLED)
        assert sent == ["completed", "open"], gap
        sent.clear()
        expect(page.locator(".work-entry[open]")).to_have_count(0)
    items = api(page, f"/api/v2/workspaces/{workspace}/work-page?limit=9", method="GET")["items"]
    beta = next(item for item in items if item["data"]["title"] == "Beta")
    move(page, workspace, move(page, workspace, beta, "active"), "blocked")
    page.reload()
    lb.wait_for_workspace_list(page)
    sent.clear()
    page.wait_for_timeout(SETTLED)
    x, y = center(circle(page, "Beta", "Resume"))
    page.mouse.click(x, y)
    expect(row(page, "Beta").locator(".row-status")).to_have_text("active")
    page.mouse.click(x, y)
    page.wait_for_timeout(SETTLED)
    # The system counts this as the second half of a slow double click.
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.wait_for_timeout(100)
    # Resumed, and not completed by the second half of the double click.
    assert sent == ["active"]
    expect(circle(page, "Beta")).to_be_visible()


def test_keyboard_completes_once_and_undoes_once(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    today_tasks(page, origin, provider, "Keyboard circle", ["Alpha", "Beta", "Gamma"])
    sent = record_moves(page)
    undo = undo_button(page)

    circle(page, "Alpha").focus()
    page.keyboard.press("Enter")
    expect(undo).to_be_focused()
    # A second quick Enter does not take the completion back.
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLED)
    assert sent == ["completed"]
    expect(undo).to_be_focused()
    page.keyboard.press("Enter")
    expect(circle(page, "Alpha")).to_be_focused()
    # Nor does a second quick Enter on Undo complete the task again.
    page.keyboard.press("Enter")
    page.wait_for_timeout(SETTLED)
    assert sent == ["completed", "open"]
    wait_for_titles(page, ["Alpha", "Beta", "Gamma"])

    # Holding the key down is one press. Repeated downs without an up are key repeats.
    page.keyboard.down("Enter")
    expect(undo).to_be_focused()
    page.wait_for_timeout(SETTLED)
    for _ in range(5):
        page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    page.wait_for_timeout(100)
    assert sent == ["completed", "open", "completed"]
    wait_for_titles(page, ["Beta", "Gamma"])

    # Space works like Enter, and Tab leads from Undo to the list.
    circle(page, "Beta").press("Space")
    wait_for_titles(page, ["Gamma"])
    expect(undo).to_be_focused()
    for _ in range(4):
        page.keyboard.press("Tab")
        if circle(page, "Gamma").evaluate("el => el === document.activeElement"):
            break
    expect(circle(page, "Gamma")).to_be_focused()
    page.wait_for_timeout(SETTLED)
    page.keyboard.press("Enter")
    expect(page.get_by_text("No tasks due today or overdue.", exact=True)).to_be_visible()
    expect(undo).to_be_focused()
    assert sent[3:] == ["completed", "completed"]


def test_keyboard_undo_works_while_the_list_still_reloads(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    today_tasks(page, origin, provider, "Slow undo", ["Alpha", "Beta"])
    slow_requests(page, 1500)
    sent = record_moves(page)
    circle(page, "Alpha").press("Enter")
    expect(undo_button(page)).to_be_focused()
    # After the pause the list asks for its rows again. They stay, and Undo works meanwhile.
    with page.expect_request("**/work-due?*"):
        pass
    wait_for_titles(page, ["Alpha", "Beta"])
    expect(undo_button(page)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#task-feedback")).to_have_text("Task reopened.")
    # Its row is still in place, so it is reopened there.
    expect(circle(page, "Alpha")).to_be_focused()
    assert sent == ["completed", "open"]


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_circle_by_touch_on_a_phone(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    long_title = "Pack " + mobile.LONG[5:]  # 200 characters, the longest title
    titles = ["Alpha", "Beta", "Gamma", long_title]
    today_tasks(page, origin, provider, "Touch circle", titles)
    sent = record_moves(page)
    for gap in (0, 150, 300):
        x, y = center(circle(page, titles[0]))
        page.touchscreen.tap(x, y)
        page.wait_for_timeout(gap)
        # A finger never lands on exactly the same point.
        page.touchscreen.tap(x + 6, y - 8)
        titles = titles[1:]
        wait_for_titles(page, titles)
        page.wait_for_timeout(SETTLED)
        assert sent == ["completed"], gap
        sent.clear()
    press(circle(page, long_title), touch=True)
    expect(page.locator("#task-feedback")).to_have_text(f"Completed: {long_title[:79]}\u2026")
    expect(undo_button(page)).to_be_visible()
    mobile.check(page, "completed with a long title", 360)


# Refused and uncertain answers ------------------------------------------------------


@pytest.mark.parametrize("answer", [403, 404, 409, 503, "lost"])
def test_refused_or_uncertain_completion_says_so(login_browser, answer):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    seeded(page, origin, provider, "Refused circle", task("Feed the cat"), task("Sweep"))
    sent = record_moves(page)
    page.route(
        "**/work/*/transitions",
        lambda route: route.abort() if answer == "lost" else route.fulfill(status=answer),
        times=1,
    )
    cat = circle(page, "Feed the cat")
    cat.focus()
    page.keyboard.press("Enter")
    message = {
        403: "You no longer have permission to update this task.",
        404: "You no longer have permission to update this task.",
        409: "This task changed. Refresh the work list to see its current status.",
    }.get(answer, "Could not confirm the update. Refresh the work list before trying again.")
    expect(page.locator("#task-feedback")).to_have_text(message)
    retry = page.get_by_role("button", name="Retry work list", exact=True)
    expect(retry).to_be_focused()
    expect(undo_button(page)).to_be_hidden()
    if answer in (403, 404):
        expect(page.locator("#work-items > li")).to_have_count(0)
    else:
        # The row stays, still open, and nothing can be pressed until the list reloads.
        expect(row(page, "Feed the cat").locator(".row-status")).to_have_text("open")
        expect(cat).to_be_disabled()
        expect(circle(page, "Sweep")).to_be_disabled()
        expect(page.locator(".work-entry[open]")).to_have_count(0)
    assert sent == ["completed"]
    page.wait_for_timeout(SETTLED)
    retry.click()
    expect(row(page, "Feed the cat").locator(".row-status")).to_have_text("open")
    # A 403 also withdraws the write controls until the workspaces are refreshed.
    expect(cat).to_have_count(0 if answer == 403 else 1)
