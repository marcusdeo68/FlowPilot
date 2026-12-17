"""Work list disclosure, quick views, and card actions."""

from datetime import date, timedelta

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_task_checklist_browser import api

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

CSS = "(e, p) => getComputedStyle(e)[p]"


def css(locator, prop):
    return locator.evaluate(CSS, prop)


def token(page, name):
    value = page.evaluate(
        "n => getComputedStyle(document.documentElement).getPropertyValue(n).trim()", name
    ).lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgb({r}, {g}, {b})"


def chips(row):
    return [t.strip() for t in row.locator(".chips .chip").all_text_contents()]


def reveal_card_actions(row, kind):
    from playwright.sync_api import expect

    lb.open_entry(row)
    details = row.locator("details.more-actions")
    summary = details.locator("summary")
    cancel = row.get_by_role("button", name=f"Cancel {kind}", exact=True)
    share = row.get_by_role("button", name="Share with workspace", exact=True)
    expect(summary).to_have_text("More actions")
    expect(details).to_have_js_property("open", False)
    edit = row.get_by_role("button", name=f"Edit {kind}", exact=True)
    expect(edit).to_be_hidden()
    expect(cancel).to_be_hidden()
    expect(share).to_be_hidden()
    summary.press("Enter")
    expect(details).to_have_js_property("open", True)
    expect(edit).to_be_visible()
    expect(cancel).to_be_visible()
    expect(share).to_be_visible()
    return cancel


def setup(page, origin, provider, name="Card workspace"):
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    return workspace, f"/api/v2/workspaces/{workspace}/work"


def test_task_card_groups_facts_and_shows_due_date_once(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, base = setup(page, origin, provider)
    day = page.evaluate("() => localDate()")
    project = api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": "Private"})
    api(
        page,
        base,
        {
            "item": {"kind": "task", "title": "Prepare budget", "due_date": day},
            "priority": "high",
            "project_id": project["id"],
        },
    )
    lb.seed_browser_work(page, workspace, ["Water plants"])
    page.reload()
    mobile.view(page, "Today")
    high = page.locator("#work-items > li").filter(has_text="Prepare budget")
    high.wait_for()
    expected = ["open", "High priority", "Due today"]
    detail = high.locator(".entry-details > .chips").first
    assert chips(high) == [*expected, "Project: Private", "Private"]
    toggle = high.locator(".work-entry > summary")
    expect(toggle).to_have_text("Prepare budget")
    kind = high.locator(".entry-kind")
    expect(kind).to_have_text("Task")
    expect(kind).to_be_hidden()
    expect(detail).to_be_hidden()
    expect(high.locator(".more-actions > summary")).to_be_hidden()
    expect(high.get_by_role("button")).to_have_count(0)
    private = high.get_by_text("Private", exact=True)
    expect(private).to_be_hidden()
    toggle.focus()
    before = toggle.bounding_box()
    page.keyboard.press("Enter")
    assert toggle.bounding_box() == before
    expect(kind).to_be_visible()
    expect(detail).to_be_visible()
    expect(private).to_be_visible()
    expect(high.get_by_text("Project: Private", exact=True)).to_be_visible()
    assert detail.text_content() == " · ".join(expected)
    assert detail.inner_text().replace("\xa0", " ") == " · ".join(expected)
    separators = detail.locator(".visually-hidden")
    expect(separators).to_have_count(len(expected) - 1)
    assert all(s.bounding_box()["width"] <= 1 for s in separators.all())
    page.keyboard.press("Space")
    expect(private).to_be_hidden()
    expect(detail).to_be_hidden()
    expect(toggle).to_be_focused()
    page.emulate_media(reduced_motion="reduce")
    page.mouse.move(0, 0)
    rest = css(high, "backgroundColor")
    toggle.hover()
    assert css(high, "backgroundColor") != rest
    assert css(high, "transitionDuration") == "0s"

    alert = token(page, "--fp-tone-alert-text")
    assert css(high.locator(".chip", has_text="High priority"), "color") == alert
    border = css(high, "borderLeftColor")
    assert border != alert
    mobile.view(page, "Work items")
    plain = page.locator("#work-items > li").filter(has_text="Water plants")
    plain.wait_for()
    assert css(plain, "borderLeftColor") == border

    # One filled primary per card; Edit stays first and secondary; Cancel is danger.
    start = plain.get_by_role("button", name="Start task", exact=True)
    edit = plain.get_by_role("button", name="Edit task", exact=True)
    cancel = reveal_card_actions(plain, "task")
    new_task = page.get_by_role("button", name="New task", exact=True)
    assert css(start, "backgroundColor") == css(new_task, "backgroundColor")
    assert css(edit, "backgroundColor") == token(page, "--fp-surface")
    expect(edit).to_have_class("btn-secondary")
    assert css(cancel, "color") == alert and css(cancel, "borderTopColor") == alert
    expect(
        plain.locator(".status-actions").get_by_role("button", name="Start task")
    ).to_be_visible()
    expect(plain.get_by_role("button").first).to_have_text("Edit task")
    primary = css(new_task, "backgroundColor")
    filled = [b for b in plain.get_by_role("button").all() if css(b, "backgroundColor") == primary]
    assert len(filled) == 1


def test_checklist_chip_shows_hidden_progress(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, base = setup(page, origin, provider)
    task = api(page, base, {"item": {"kind": "task", "title": "Pack for the trip"}})
    for step in ("Tent", "Stove"):
        task = api(
            page,
            f"{base}/{task['id']}/checklist",
            {"expected_version": task["version"], "text": step},
        )["task"]
    page.reload()
    row = page.locator("#work-items > li").filter(has_text="Pack for the trip")
    row.wait_for()
    bar = row.locator(".chips progress")
    expect(bar).to_have_attribute("aria-hidden", "true")
    expect(bar).to_be_hidden()
    expect(row.get_by_role("progressbar")).to_have_count(0)
    assert bar.evaluate("e => [e.max, e.value]") == [2, 0]
    lb.open_more_actions(row)
    expect(bar).to_be_visible()
    row.locator(".checklist-actions > button").click()
    row.get_by_role("checkbox", name="Tent").check()
    expect(row.locator(".chips .chip", has_text="Checklist")).to_have_text("Checklist 1/2")
    expect(row.locator(".chips progress")).to_have_attribute("aria-hidden", "true")
    assert row.locator(".chips progress").evaluate("e => e.value") == 1
    row.get_by_role("checkbox", name="Stove").check()
    expect(row.locator(".chips .chip", has_text="Checklist")).to_have_text("Checklist 2/2")
    assert row.locator(".chips progress").evaluate("e => e.value") == 2
    expect(row.locator(".item-facts")).to_be_visible()


def test_event_card_uses_info_tone_and_danger_cancel(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, base = setup(page, origin, provider)
    api(
        page,
        base,
        {
            "item": {
                "kind": "event",
                "title": "Campfire night",
                "starts_at": "2031-07-08T18:00:00Z",
                "ends_at": "2031-07-08T20:00:00Z",
                "time_zone": "UTC",
            }
        },
    )
    page.reload()
    row = page.locator("#work-items > li").filter(has_text="Campfire night")
    row.wait_for()
    assert chips(row) == ["scheduled", "Private"]
    toggle = row.locator(".work-entry > summary")
    expect(toggle).to_have_text("Campfire night")
    kind = row.locator(".entry-kind")
    expect(kind).to_have_text("Event")
    expect(kind).to_be_hidden()
    times = row.locator(".entry-details time")
    expect(times).to_have_count(2)
    expect(times.first).to_be_hidden()
    expect(times.last).to_be_hidden()
    toggle.click()
    expect(kind).to_be_visible()
    expect(times.first).to_be_visible()
    expect(times.last).to_be_visible()
    scheduled, private = (row.locator(".chips .chip").nth(i) for i in range(2))
    expect(private).to_be_visible()
    info = token(page, "--fp-tone-info-bg")
    assert css(scheduled, "backgroundColor") == info != css(private, "backgroundColor")
    assert css(kind, "color") == token(page, "--fp-tone-info-text")
    cancel = reveal_card_actions(row, "event")
    expect(cancel).to_have_class("btn-danger")
    assert css(cancel, "color") == token(page, "--fp-tone-alert-text")
    expect(row.get_by_role("button", name="Edit event", exact=True)).to_have_class("btn-secondary")


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK, mobile.MOBILE["414"]],
    ids=["360", "360-dark", "414"],
)
def test_cards_fit_phones_and_pass_axe(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    width = login_browser_context["viewport"]["width"]
    workspace, base = setup(page, origin, provider)
    project = api(page, f"/api/v2/workspaces/{workspace}/projects", {"name": "p" * 100})
    day = page.evaluate("() => localDate()")
    task = api(
        page,
        base,
        {
            "item": {"kind": "task", "title": "t" * 200, "due_date": day},
            "priority": "high",
            "project_id": project["id"],
        },
    )
    api(
        page,
        f"{base}/{task['id']}/checklist",
        {"expected_version": task["version"], "text": "Step"},
    )
    page.reload()
    row = page.locator("#work-items > li").first
    row.wait_for()
    primary = row.locator(".entry-details > .chips").first
    expect(primary.locator(".chip")).to_have_count(4)
    expect(primary).to_be_hidden()
    title = row.locator(".work-entry > summary > strong")
    expect(title).to_have_text("t" * 200)
    assert title.evaluate(
        "e => e.clientHeight <= 3 * parseFloat(getComputedStyle(e).lineHeight) + 1"
    )
    assert title.evaluate("e => e.scrollHeight > e.clientHeight")
    mobile.check(page, "task cards", width)
    row.locator(".work-entry > summary").click()
    expect(primary).to_be_visible()
    assert title.evaluate("e => e.scrollHeight <= e.clientHeight + 1")
    expect(row.locator(".item-facts .chip")).to_have_text(["Project: " + "p" * 100, "Private"])
    mobile.check(page, "expanded task cards", width)
    lb.open_more_actions(row)
    mobile.check(page, "task menu", width)
    mobile.view(page, "Today")
    page.locator("#work-items > li").first.wait_for()
    mobile.check(page, "today cards", width)


def test_quick_views_replace_and_restore_advanced_filters(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, base = setup(page, origin, provider)
    today = date.fromisoformat(page.evaluate("() => localDate()"))
    cases = [
        ("Due today", 0, "normal"),
        ("On the last day", 6, "normal"),
        ("Overdue", -1, "high"),
        ("After the window", 7, "high"),
        ("Undated", None, "low"),
    ]
    for title, offset, priority in cases:
        due = today + timedelta(days=offset) if offset is not None else None
        lb.seed_browser_work(
            page, workspace, [title], due_date=due and due.isoformat(), priority=priority
        )
    finished = api(
        page,
        base,
        {
            "item": {"kind": "task", "title": "Canceled", "due_date": today.isoformat()},
            "priority": "high",
        },
    )
    api(
        page,
        f"{base}/{finished['id']}/transitions",
        {"expected_version": finished["version"], "target": "canceled"},
    )
    page.reload()

    titles = page.locator("#work-items .work-entry > summary > strong")
    tools = page.locator("#work-tools")
    tools.locator("summary").click()
    priority = page.locator("#work-priority")
    priority.select_option("low")
    expect(titles).to_have_text(["Undated"])
    due_soon = page.get_by_role("button", name="Due soon", exact=True)
    high_priority = page.get_by_role("button", name="High priority", exact=True)

    due_soon.press("Enter")
    expect(due_soon).to_have_attribute("aria-pressed", "true")
    expect(due_soon).to_be_focused()
    expect(tools.locator("summary")).to_be_hidden()
    expect(priority).to_be_hidden()
    expect(titles).to_have_text(["Due today", "On the last day"])
    high_priority.click()
    expect(due_soon).to_have_attribute("aria-pressed", "false")
    expect(high_priority).to_have_attribute("aria-pressed", "true")
    expect(titles).to_have_text(["After the window", "Overdue"])
    high_priority.click()
    expect(high_priority).to_have_attribute("aria-pressed", "false")
    expect(priority).to_have_value("low")
    expect(titles).to_have_text(["Undated"])

    high_priority.click()
    expect(titles).to_have_text(["After the window", "Overdue"])
    page.reload()
    expect(high_priority).to_have_attribute("aria-pressed", "false")
    expect(titles).to_have_text(["Undated"])
    mobile.view(page, "Today")
    expect(high_priority).to_be_hidden()
    expect(titles).to_have_text(["Overdue", "Due today"])


def test_due_soon_paginates_without_showing_later_dates(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = setup(page, origin, provider)
    today = date.fromisoformat(page.evaluate("() => localDate()"))
    today_titles = [f"Due now {index:02d}" for index in range(21)]
    lb.seed_browser_work(page, workspace, today_titles, due_date=today.isoformat())
    lb.seed_browser_work(
        page, workspace, ["Later"], due_date=(today + timedelta(days=7)).isoformat()
    )
    page.reload()
    page.get_by_role("button", name="Due soon", exact=True).click()

    titles = page.locator("#work-items .work-entry > summary > strong")
    expect(titles).to_have_count(20)
    more = page.get_by_role("button", name="Load more", exact=True)
    more.click()
    expect(titles).to_have_count(21)
    assert sorted(titles.all_text_contents()) == today_titles
    expect(more).to_be_hidden()


def test_inbox_badge_is_a_chip_with_state(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup(page, origin, provider)
    mobile.view(page, "Private inbox")
    lb.capture_source_in_browser(page, "Synthetic call", "Call notes", "Plan the picnic menu")
    badge = page.locator("#source-items li .chip").first
    expect(badge).to_have_attribute("data-state", "none")
    expect(badge).to_have_text("No suggestion")
