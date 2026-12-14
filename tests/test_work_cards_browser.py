"""Work items as cards with chips and button roles (0109b)."""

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
    return [t.strip() for t in row.locator(".chips .chip").all_inner_texts()]


def setup(page, origin, provider, name="Card workspace"):
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    return workspace, f"/api/v2/workspaces/{workspace}/work"


def test_task_card_shows_chips_with_unchanged_text(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace, _ = setup(page, origin, provider)
    day = page.evaluate("() => localDate()")
    lb.seed_browser_work(page, workspace, ["Prepare budget"], due_date=day, priority="high")
    lb.seed_browser_work(page, workspace, ["Water plants"])
    page.reload()
    mobile.view(page, "Today")
    high = page.locator("#work-items > li").filter(has_text="Prepare budget")
    high.wait_for()
    expected = ["task", "open", "High priority", "Due today", f"Due {day}", "Private"]
    assert chips(high) == expected
    detail = high.locator(".chips")
    assert detail.text_content() == " · ".join(expected)
    assert detail.inner_text().replace("\xa0", " ") == " · ".join(expected)
    separators = high.locator(".chips .visually-hidden")
    expect(separators).to_have_count(len(expected) - 1)
    assert all(s.bounding_box()["width"] <= 1 for s in separators.all())

    alert = token(page, "--fp-tone-alert-text")
    assert css(high.locator(".chip", has_text="High priority"), "color") == alert
    assert css(high, "borderLeftColor") == alert
    mobile.view(page, "Work items")
    plain = page.locator("#work-items > li").filter(has_text="Water plants")
    plain.wait_for()
    assert css(plain, "borderLeftColor") != alert

    # One filled primary per card; Edit stays first and secondary; Cancel is danger.
    start = plain.get_by_role("button", name="Start task", exact=True)
    edit = plain.get_by_role("button", name="Edit task", exact=True)
    cancel = plain.get_by_role("button", name="Cancel task", exact=True)
    new_task = page.get_by_role("button", name="New task", exact=True)
    assert css(start, "backgroundColor") == css(new_task, "backgroundColor")
    assert css(edit, "backgroundColor") == css(plain, "backgroundColor")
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
    expect(row.get_by_role("progressbar")).to_have_count(0)
    assert bar.evaluate("e => [e.max, e.value]") == [2, 0]
    row.locator(".checklist-actions > button").click()
    row.get_by_role("checkbox", name="Tent").check()
    expect(row.locator(".chips .chip", has_text="Checklist")).to_have_text("Checklist 1/2")
    expect(row.locator(".chips progress")).to_have_attribute("aria-hidden", "true")
    assert row.locator(".chips progress").evaluate("e => e.value") == 1
    row.get_by_role("checkbox", name="Stove").check()
    expect(row.locator(".chips .chip", has_text="Checklist")).to_have_text("Checklist 2/2")
    assert row.locator(".chips progress").evaluate("e => e.value") == 2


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
    assert chips(row) == ["event", "scheduled", "Private"]
    event, scheduled, private = (row.locator(".chips .chip").nth(i) for i in range(3))
    info = css(event, "backgroundColor")
    assert css(scheduled, "backgroundColor") == info != css(private, "backgroundColor")
    assert css(row, "borderLeftColor") == token(page, "--fp-tone-info-text")
    cancel = row.get_by_role("button", name="Cancel event", exact=True)
    expect(cancel).to_have_class("btn-danger")
    assert css(cancel, "color") == token(page, "--fp-tone-alert-text")
    expect(row.get_by_role("button", name="Edit event", exact=True)).to_have_class("btn-secondary")


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK, mobile.MOBILE["414"]],
    ids=["360", "360-dark", "414"],
)
def test_cards_fit_phones_and_pass_axe(login_browser, login_browser_context):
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
    assert row.locator(".chips .chip").count() >= 6
    mobile.check(page, "task cards", width)
    mobile.view(page, "Today")
    page.locator("#work-items > li").first.wait_for()
    mobile.check(page, "today cards", width)


def test_inbox_badge_is_a_chip_with_state(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    setup(page, origin, provider)
    mobile.view(page, "Private inbox")
    lb.capture_source_in_browser(page, "Synthetic call", "Call notes", "Plan the picnic menu")
    badge = page.locator("#source-items li .chip").first
    expect(badge).to_have_attribute("data-state", "none")
    expect(badge).to_have_text("No suggestion")
