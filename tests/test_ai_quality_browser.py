"""AI quality in Your data (0128), in Chromium against the real report route."""

import json

import pytest
import test_ai_quality_report as qr
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

ROUTE = "**/api/v2/ai/quality-report?*"


def start(login_browser, name="Quality workspace"):
    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, name)
    me = json.loads(lb.fetch(page, "/api/v2/me")["text"])["id"]
    return page, workspace, me


def cells(page, label):
    """The values beside a row label, in column order."""
    row = page.locator("#ai-quality-report tr").filter(
        has=page.get_by_role("rowheader", name=label, exact=True)
    )
    return row.locator("td").all_text_contents()


def fact(page, label):
    return page.locator("#ai-quality-report dt", has_text=label).locator("+ dd").text_content()


def shown(page, text):
    from playwright.sync_api import expect

    expect(page.locator("#ai-quality-status")).to_have_text(text)


def seed(engine, workspace, me):
    qr.usage(engine, me, cost=4000, latency=1200, counts=(2, 1, 1, 0))
    qr.usage(engine, me, prompt="email-v1", outcome="none", cost=100, latency=800)
    qr.reply_events(engine, workspace, me, ["ai_filled", "edited", "approved", "saved"])
    return [
        qr.proposal(engine, workspace, me, reference=f"gmail:{n}", candidate=1) for n in range(3)
    ]


def review(page, workspace, proposal, decision, *, title=None):
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    headers = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
    path, version = f"/api/v2/workspaces/{workspace}/proposals/{proposal}", 1
    if title:
        body = json.dumps({"expected_version": 1, "title": title, "due_date": None})
        changed = lb.fetch(page, path, method="PATCH", headers=headers, body=body)
        assert changed["status"] == 200, changed
        version = json.loads(changed["text"])["version"]
    body = json.dumps({"expected_version": version, "decision": decision})
    done = lb.fetch(page, path + "/review", method="POST", headers=headers, body=body)
    assert done["status"] == 200, done


def test_a_person_sees_their_own_counts_with_missing_numbers_named(login_browser, pg):
    page, workspace, me = start(login_browser)
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    first, second, _ = seed(pg[0], workspace, me)
    review(page, workspace, first, "accept", title="Corrected title")
    review(page, workspace, second, "dismiss")
    with page.expect_request(ROUTE) as sent:
        mobile.view(page, "Your data")
    assert sent.value.url.endswith("?days=30") and sent.value.headers["x-csrf-token"]
    shown(page, "Showing AI use in the last 30 days.")

    assert cells(page, "All requests") == ["1", "1", "0"]
    assert cells(page, "Gave a suggestion or reply") == ["1", "0", "0"]
    assert cells(page, "No new tasks to suggest") == ["0", "1", "0"]
    assert cells(page, "FlowPilot error") == []  # outcomes that never happened are left out
    assert cells(page, "Suggestions made") == ["0", "3"]
    assert cells(page, "You accepted") == ["0", "1"]
    assert cells(page, "You dismissed") == ["0", "1"]
    assert cells(page, "Waiting for you") == ["0", "1"]
    assert cells(page, "You corrected (also counted above)") == ["0", "1"]
    assert cells(page, "Typical time to decide")[0] == "Not enough data"
    assert cells(page, "Possible tasks found") == ["4", "Unknown"]
    assert cells(page, "Repeated an open task") == ["25% (1 of 4)", "Unknown"]
    assert cells(page, "Not backed by the text") == ["25% (1 of 4)", "Unknown"]
    assert cells(page, "Not a task") == ["0% (0 of 4)", "Unknown"]
    assert cells(page, "Requests with no skip record (left out of percentages)") == ["0", "1"]
    assert fact(page, "Replies the AI wrote") == "1"
    assert fact(page, "Then saved to Gmail") == "1"
    assert fact(page, "spend in this period") == "Less than $0.01"
    assert fact(page, "Typical AI response time") == "1 second"
    assert fact(page, "Requests timed") == "2"
    text = page.locator("#ai-quality").inner_text()
    assert "TITLE-7f3a" not in text and "Corrected title" not in text and workspace not in text
    assert csp == []


def test_an_empty_account_is_told_so_without_zero_rates(login_browser):
    page, *_ = start(login_browser)
    mobile.view(page, "Your data")
    shown(page, "No AI requests in the last 30 days.")
    assert cells(page, "Not a task") == ["Not enough data", "Not enough data"]
    assert fact(page, "Then approved") == "0"
    assert cells(page, "You accepted") == ["0", "0"]
    assert fact(page, "Typical AI response time") == "Not enough data"
    assert fact(page, "spend in this period") == "$0.00"
    assert "0%" not in page.locator("#ai-quality-report").inner_text()


def test_every_outcome_amount_and_reply_count_is_shown_exactly(login_browser):
    page, *_ = start(login_browser)
    labels = {
        "proposed": "Gave a suggestion or reply",
        "abstained": "AI chose not to answer",
        "none": "No new tasks to suggest",
        "invalid_output": "Answer could not be used",
        "unavailable": "AI service was unavailable",
        "misconfigured": "AI setup problem (for the app owner)",
        "provider_error": "AI service refused the request",
        "discarded": "Not saved because something changed meanwhile",
        "failed": "FlowPilot error",
        "unsettled": "Not finished",
    }
    outcomes = []

    def answer(route):
        body = route.fetch().json()
        outcomes.extend(body["requests"]["notes"])
        for offset, kind in enumerate(("notes", "email", "replies")):
            for index, outcome in enumerate(body["requests"][kind]):
                body["requests"][kind][outcome] = 100 * (offset + 1) + index
        body["reply_drafts"].update(
            ai_filled=9, edited_after_fill=7, approved_after_fill=5, saved_after_fill=3
        )
        body["cost"].update(
            window_microusd=1_234_560_000,
            this_month_microusd=20_500_000,
            monthly_budget_microusd=10_000,
        )
        body["latency_ms"].update(count=8, p50=1_500, p95=12_300)
        route.fulfill(json=body)

    page.route(ROUTE, answer)
    mobile.view(page, "Your data")
    shown(page, "Showing AI use in the last 30 days.")
    # The server's own outcome names: a new one would need a label here and in the page.
    assert sorted(outcomes) == sorted(labels)
    for index, outcome in enumerate(outcomes):
        expected = [str(100 * kind + index) for kind in (1, 2, 3)]
        assert cells(page, labels[outcome]) == expected, outcome
    assert cells(page, "Other") == []
    assert fact(page, "Replies the AI wrote") == "9"
    assert fact(page, "Then edited") == "7"
    assert fact(page, "Then approved") == "5"
    assert fact(page, "Then saved to Gmail") == "3"
    assert fact(page, "spend in this period") == "$1,234.56"
    assert fact(page, "spend this month (UTC)") == "$20.50"
    assert fact(page, "Monthly AI budget when AI is on") == "$0.01"
    assert fact(page, "Typical AI response time") == "1.5 seconds"
    assert fact(page, "Slow response time") == "12.3 seconds"


def test_signing_out_empties_a_report_that_is_showing(login_browser, pg):
    from playwright.sync_api import expect

    page, workspace, me = start(login_browser)
    seed(pg[0], workspace, me)
    mobile.view(page, "Your data")
    shown(page, "Showing AI use in the last 30 days.")
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.get_by_role("link", name="Sign in", exact=True)).to_be_visible()
    expect(page.locator("#ai-quality-report")).to_be_empty()
    expect(page.locator("#ai-quality-status")).to_be_empty()


def test_the_period_is_sent_and_changes_the_counts(login_browser, pg):
    page, _, me = start(login_browser)
    qr.usage(pg[0], me, age="20 days")
    mobile.view(page, "Your data")
    shown(page, "Showing AI use in the last 30 days.")
    for days, message in ((7, "No AI requests"), (90, "Showing AI use")):
        with page.expect_request(ROUTE) as sent:
            page.get_by_label("Period", exact=True).select_option(str(days))
        assert sent.value.url.endswith(f"?days={days}")
        shown(page, f"{message} in the last {days} days.")


@pytest.mark.parametrize("late", ["answer", "failure"])
def test_a_late_answer_for_another_period_is_ignored(login_browser, late):
    page, *_ = start(login_browser)
    held = []
    page.route("**/api/v2/ai/quality-report?days=30", lambda route: held.append(route))
    with page.expect_request(ROUTE):
        mobile.view(page, "Your data")
    page.get_by_label("Period", exact=True).select_option("7")
    shown(page, "No AI requests in the last 7 days.")
    with page.expect_event("requestfinished", lambda r: r.url.endswith("days=30")):
        if late == "answer":
            held[0].continue_()
        else:
            held[0].fulfill(status=503, json={"detail": "synthetic"})
    page.evaluate("() => new Promise(done => setTimeout(done, 100))")
    shown(page, "No AI requests in the last 7 days.")
    assert page.locator("#retry-ai-quality").is_hidden()


def test_a_failure_offers_retry_and_leaves_the_rest_of_your_data_working(login_browser):
    from playwright.sync_api import expect

    page, *_ = start(login_browser)
    page.route(ROUTE, lambda route: route.fulfill(status=503, json={"detail": "synthetic"}))
    mobile.view(page, "Your data")
    shown(page, "Could not load AI quality.")
    expect(page.locator("#ai-quality-report")).to_be_empty()
    with page.expect_download():
        page.get_by_role("button", name="Download my data", exact=True).click()
    page.unroute(ROUTE)
    page.get_by_role("button", name="Retry AI quality", exact=True).click()
    expect(page.locator("#ai-quality-heading")).to_be_focused()
    shown(page, "No AI requests in the last 30 days.")
    expect(page.locator("#retry-ai-quality")).to_be_hidden()


@pytest.mark.parametrize("broken", ["empty", "text for a number"])
def test_an_unexpected_answer_shows_no_partial_report(login_browser, broken):
    from playwright.sync_api import expect

    page, *_ = start(login_browser)

    def answer(route):
        body = {}
        if broken != "empty":
            body = route.fetch().json()
            body["latency_ms"]["count"] = "<b>12</b>"
        route.fulfill(json=body)

    page.route(ROUTE, answer)
    mobile.view(page, "Your data")
    shown(page, "Could not load AI quality.")
    expect(page.locator("#ai-quality-report")).to_be_empty()
    expect(page.locator("#retry-ai-quality")).to_be_visible()


def test_no_report_hides_the_section_only(login_browser):
    from playwright.sync_api import expect

    page, *_ = start(login_browser)
    page.route(ROUTE, lambda route: route.fulfill(status=404, json={"detail": "Not found"}))
    mobile.view(page, "Your data")
    expect(page.locator("#ai-quality")).to_be_hidden()
    expect(page.get_by_role("button", name="Download my data", exact=True)).to_be_visible()


def test_a_report_gone_at_retry_keeps_focus_in_your_data(login_browser):
    from playwright.sync_api import expect

    page, *_ = start(login_browser)
    page.route(ROUTE, lambda route: route.fulfill(status=503, json={"detail": "synthetic"}))
    mobile.view(page, "Your data")
    shown(page, "Could not load AI quality.")
    page.unroute(ROUTE)
    page.route(ROUTE, lambda route: route.fulfill(status=404, json={"detail": "Not found"}))
    page.get_by_role("button", name="Retry AI quality", exact=True).click()
    expect(page.locator("#ai-quality")).to_be_hidden()
    expect(page.locator("#data-heading")).to_be_focused()


def test_an_ended_session_signs_out_and_empties_the_report(login_browser):
    from playwright.sync_api import expect

    page, *_ = start(login_browser)
    mobile.view(page, "Your data")
    shown(page, "No AI requests in the last 30 days.")
    page.route(ROUTE, lambda route: route.fulfill(status=401, json={"detail": "synthetic"}))
    page.get_by_label("Period", exact=True).select_option("7")
    expect(page.get_by_text("Your session is unavailable.", exact=False)).to_be_visible()
    expect(page.locator("#ai-quality-report")).to_be_empty()


@pytest.mark.parametrize("leave", ["view", "workspace", "sign out"])
def test_an_answer_held_while_leaving_shows_nothing_later(login_browser, leave):
    from playwright.sync_api import expect

    page, first, _ = start(login_browser)
    origin = login_browser[2]
    if leave == "workspace":
        lb.create_workspace_in_browser(page, origin, "Second workspace")
    mobile.view(page, "Your data")
    shown(page, "No AI requests in the last 30 days.")
    held = []
    page.route("**/api/v2/ai/quality-report?days=90", lambda route: held.append(route))
    with page.expect_request(ROUTE):
        page.get_by_label("Period", exact=True).select_option("90")
    if leave == "view":
        lb.open_navigation(page)
        page.get_by_role("button", name="Notes", exact=True).click()
    elif leave == "workspace":
        page.get_by_label("Workspace", exact=True).select_option(first)
    else:
        page.get_by_role("button", name="Sign out", exact=True).click()
        expect(page.get_by_role("link", name="Sign in", exact=True)).to_be_visible()
    expect(page.locator("#ai-quality-days")).to_have_value("30")
    with page.expect_event("requestfinished", lambda r: r.url.endswith("days=90")):
        held[0].fulfill(status=503, json={"detail": "synthetic"})
    page.evaluate("() => new Promise(done => setTimeout(done, 100))")
    assert "Could not load" not in (page.locator("#ai-quality-status").text_content() or "")
    if leave != "workspace":
        expect(page.locator("#ai-quality")).to_be_hidden()
        expect(page.locator("#ai-quality-report")).to_be_empty()


def test_the_report_shows_when_the_workspace_summary_fails(login_browser):
    page, *_ = start(login_browser)
    page.route("**/my-data", lambda route: route.fulfill(status=503, json={"detail": "synthetic"}))
    mobile.view(page, "Your data")
    page.get_by_text("Could not load your data summary.", exact=False).wait_for()
    shown(page, "No AI requests in the last 30 days.")


@pytest.mark.parametrize(
    "login_browser_context", [mobile.MOBILE["360"], mobile.MOBILE_DARK], ids=["360", "360-dark"]
)
def test_the_full_report_fits_phones_and_passes_axe(login_browser, login_browser_context):
    page, *_ = start(login_browser)

    def crowded(route):
        body = route.fetch().json()
        for kind in body["requests"].values():
            kind.update(dict.fromkeys(kind, 1_234_567))
        for kind in body["candidates"].values():
            kind.update(dict.fromkeys(kind, 1_234_567))
            for key in ("duplicate", "ungrounded", "not_task"):
                kind[key + "_rate"] = 0.333
        for kind in body["suggestions"].values():
            kind.update(dict.fromkeys(kind, 1_234_567))
        body["cost"]["window_microusd"] = 1_234_567_890_123
        route.fulfill(json=body)

    page.route(ROUTE, crowded)
    mobile.view(page, "Your data")
    shown(page, "Showing AI use in the last 30 days.")
    assert cells(page, "Not finished") == ["1,234,567"] * 3
    mobile.check(page, "ai quality", 360)
