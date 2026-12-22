"""The circle completes a task in Chromium (0142): one press, one change, with Undo beside it."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api
from test_task_reopen_browser import DETACHED, move, row, seeded, task

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

# SAME_PRESS_MS in workspace.js, with room for a busy machine.
SETTLED = 700


def circle(page, title, verb="Complete task"):
    return page.get_by_role("button", name=f"{verb}: {title}", exact=True)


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
        circle(page, "Water plants").click()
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
    # Back where the press began: its circle, with the details still shut.
    expect(circle(page, "Water plants")).to_be_focused()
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
    circle(page, "Stuck chore", "Resume").click()
    expect(stuck_row.locator(".row-status")).to_have_text("active")
    expect(page.locator(".work-entry[open]")).to_have_count(0)
    expect(circle(page, "Stuck chore")).to_be_focused()
    page.wait_for_timeout(SETTLED)

    # Active: the circle completes. Any status keeps the row, which has no circle button now.
    circle(page, "Stuck chore").click()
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
    circle(page, "Is the rent paid?").click()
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
    expect(first.locator(".row-action")).to_be_focused()
    expect(row(page, "Due 2026-02-28")).to_contain_text("Repeats monthly")
    page.wait_for_timeout(SETTLED)
    # The default list hides finished work, so the message also says where it went.
    circle(page, "Fold <b>laundry</b>").click()
    expect(feedback).to_have_text(
        "Completed: Fold <b>laundry</b>. To see it, choose Any status or Completed in Task status."
    )


# Accidental second presses -------------------------------------------------------


@pytest.mark.parametrize(
    ("delay", "gaps"),
    # Slow: the list comes back after about 600 ms, just before an impatient second click.
    [(0, (0, 50, 120, 200, 300, 400)), (250, (0, 300, 600, 700, 800, 900))],
    ids=["fast", "slow"],
)
def test_second_click_in_the_same_place_changes_nothing(login_browser, delay, gaps):
    """Rows move up under a resting mouse. Real clicks at several gaps, one completion each."""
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
        # The next row, or Undo, is where the first circle was; neither was pressed.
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


def test_slow_double_click_and_presses_elsewhere(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    titles = ["First", "Second", "Third", "Fourth"]
    today_tasks(page, origin, provider, "Counted clicks", ["Zeroth", *titles])
    # The message and Undo now take their space, so later rows move exactly into place.
    circle(page, "Zeroth").click()
    wait_for_titles(page, titles)
    page.wait_for_timeout(SETTLED)
    sent = record_moves(page)
    x, y = center(circle(page, "First"))
    page.mouse.click(x, y)
    wait_for_titles(page, titles[1:])
    page.wait_for_timeout(SETTLED)
    assert center(circle(page, "Second")) == (x, y)
    # The system counts this as the second half of a slow double click.
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.wait_for_timeout(100)
    assert sent == ["completed"]
    wait_for_titles(page, titles[1:])
    # A press on another circle counts at once, however quickly it follows.
    circle(page, "Second").click()
    wait_for_titles(page, ["Third", "Fourth"])
    fourth = center(circle(page, "Fourth"))
    page.mouse.click(*fourth)
    wait_for_titles(page, ["Third"])
    assert sent == ["completed"] * 3
    expect(page.locator("#task-feedback")).to_have_text("Completed: Fourth")


def test_double_click_on_undo_or_a_blocked_circle_acts_once(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = today_tasks(page, origin, provider, "Undo twice", ["Alpha", "Beta"])
    sent = record_moves(page)
    for gap in (0, 120, 300):
        circle(page, "Alpha").click()
        wait_for_titles(page, ["Beta"])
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
    x, y = center(circle(page, "Beta", "Resume"))
    page.mouse.click(x, y)
    expect(row(page, "Beta").locator(".row-status")).to_have_text("active")
    page.mouse.click(x, y)
    page.wait_for_timeout(SETTLED)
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
    page.wait_for_timeout(SETTLED)
    expect(page.get_by_text("Loading work items\u2026", exact=True)).to_be_visible()
    page.keyboard.press("Enter")
    expect(page.locator("#task-feedback")).to_have_text("Task reopened.")
    wait_for_titles(page, ["Alpha", "Beta"])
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
    circle(page, long_title).tap()
    expect(page.locator("#task-feedback")).to_have_text(f"Completed: {long_title}")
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
    assert page.evaluate("quickPress === undefined")  # Retry works at once.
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
