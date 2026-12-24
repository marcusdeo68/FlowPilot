"""FlowPilot reopens where a person left off, in this browser only (0105b)."""

import json
import re
from urllib.parse import urlsplit

import pytest
import test_login_browser as lb

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

PREFIX = "flowpilot.place.v1."
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def places(page):
    return page.evaluate(
        """prefix => Object.fromEntries(Object.keys(localStorage)
          .filter(key => key.startsWith(prefix)).map(key => [key, localStorage.getItem(key)]))""",
        PREFIX,
    )


def reload(page):
    page.reload()
    lb.wait_for_workspace_list(page)


def two_workspaces(page, origin, provider):
    lb.open_workspace(page, origin, provider)
    alpha = lb.create_workspace_in_browser(page, origin, "Alpha synthetic")
    zulu = lb.create_workspace_in_browser(page, origin, "Zulu synthetic")
    return alpha, zulu


def test_reload_reopens_the_last_workspace_view_and_filters(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    alpha, zulu = two_workspaces(page, origin, provider)
    workspace = page.get_by_label("Workspace", exact=True)
    # The list is alphabetical, so a fresh browser would open Alpha.
    reload(page)
    expect(workspace).to_have_value(zulu)

    page.get_by_role("button", name="Today", exact=True).click()
    reload(page)
    expect(workspace).to_have_value(zulu)
    expect(page.get_by_role("button", name="Today", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )

    page.get_by_role("button", name="Work items", exact=True).click()
    workspace.select_option(alpha)
    lb.open_work_tools(page)
    page.get_by_label("Task status", exact=True).select_option("")
    page.get_by_label("Priority filter", exact=True).select_option("high")
    page.get_by_label("Sort by", exact=True).select_option("due")
    with page.expect_request(lambda r: "/work-page/sorted?" in r.url) as first:
        reload(page)
    assert "priority=high" in first.value.url and "sort=due" in first.value.url
    assert "task_status" not in first.value.url
    expect(workspace).to_have_value(alpha)
    lb.open_work_tools(page)
    expect(page.get_by_label("Task status", exact=True)).to_have_value("")
    expect(page.get_by_label("Priority filter", exact=True)).to_have_value("high")
    expect(page.get_by_label("Sort by", exact=True)).to_have_value("due")

    # A second tab opens on the same place.
    other = context.new_page()
    other.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(other)
    expect(other.get_by_label("Workspace", exact=True)).to_have_value(alpha)

    # Only IDs and option values are stored, keyed by the person's ID.
    stored = places(page)
    assert len(stored) == 1
    key, raw = next(iter(stored.items()))
    assert UUID.match(key.removeprefix(PREFIX))
    entry = json.loads(raw)
    assert entry == {
        "workspace": alpha,
        "view": "work",
        "work": {"view": "all", "status": "", "priority": "high", "sort": "due"},
    }
    assert "synthetic" not in raw.lower()


def test_access_and_data_views_are_never_where_flowpilot_reopens(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    two_workspaces(page, origin, provider)
    page.get_by_role("button", name="Notes", exact=True).click()
    lb.open_settings(page)
    page.get_by_role("button", name="Your data", exact=True).click()
    reload(page)
    expect(page.get_by_role("button", name="Notes", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        "x" * 2000,
        json.dumps({"workspace": "<img src=x onerror=alert(1)>", "view": "today"}),
        json.dumps({"workspace": "OWN", "view": "access", "work": {"view": "saved-task"}}),
        json.dumps({"workspace": "OWN", "view": "work", "work": {"status": "<b>", "sort": 7}}),
        json.dumps({"workspace": "00000000-0000-4000-8000-000000000000", "view": "today"}),
    ],
    ids=["malformed", "oversized", "hostile-id", "forbidden-views", "bad-values", "unlisted"],
)
def test_tampered_or_stale_places_fall_back_to_defaults(login_browser, raw):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    alpha, zulu = two_workspaces(page, origin, provider)
    (key,) = places(page)
    page.evaluate("([key, raw]) => localStorage.setItem(key, raw)", [key, raw.replace("OWN", zulu)])
    probes = []
    page.on("request", lambda r: "/workspaces/0000" in r.url and probes.append(r.url))
    reload(page)
    expected = zulu if "OWN" in raw else alpha
    expect(page.get_by_label("Workspace", exact=True)).to_have_value(expected)
    expect(page.get_by_role("button", name="Work items", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.get_by_label("Work view", exact=True)).to_have_value("all")
    lb.open_work_tools(page)
    expect(page.get_by_label("Task status", exact=True)).to_have_value("unfinished_work")
    expect(page.get_by_label("Sort by", exact=True)).to_have_value("")
    assert probes == [] and errors == []


def test_sign_out_forgets_the_place_and_another_tab_stops_saving(login_browser):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    two_workspaces(page, origin, provider)
    stale = context.new_page()
    # Sign-out ends this tab's session too. Any answer that reaches it afterwards is a 401,
    # which hides the workspace, so a choice made there would prove nothing. Hold them all.
    needed, held = ("session", "me", "workspaces"), []

    def hold(route):
        name = urlsplit(route.request.url).path.removeprefix("/api/v2/")
        background = route.request.resource_type == "fetch" and name not in needed
        held.append(route) if background else route.continue_()

    stale.route("**/api/v2/**", hold)
    stale.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(stale)
    # Added after the page's own listener, so the page has heard of it once this is set.
    stale.evaluate(
        """() => addEventListener("storage", event => {
            if (event.newValue === null) window.heardSignOut = true;
        })"""
    )
    assert places(page)
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.get_by_text("You are signed out.", exact=True)).to_be_visible()
    assert places(page) == {}
    # The other tab learns of the sign-out and does not write the place back.
    stale.wait_for_function("() => window.heardSignOut")
    lb.open_work_tools(stale)
    stale.get_by_label("Priority filter", exact=True).select_option("low")
    stale.wait_for_timeout(500)
    assert places(stale) == {}
    # Then its answers arrive: it says that the session ended, and still writes nothing.
    assert held
    for route in held:
        route.continue_()
    expect(stale.locator("#session-status")).to_contain_text("Your session is unavailable.")
    expect(stale.locator("#workspace")).to_be_hidden()
    assert places(stale) == {}


def test_blocked_storage_keeps_flowpilot_working(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    page.add_init_script("Storage.prototype.setItem = function () { throw new Error('quota'); };")
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Blocked storage")
    page.get_by_role("button", name="Today", exact=True).click()
    expect(page.get_by_role("button", name="Today", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert errors == []


def test_refresh_after_a_failed_profile_load_still_reopens_the_place(login_browser):
    """A transient /me failure must not replace the saved place (#117 audit F2)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, zulu = two_workspaces(page, origin, provider)
    page.get_by_role("button", name="Today", exact=True).click()
    saved = places(page)
    failures = []

    def fail_once(route):
        if not failures:
            failures.append(route.request.url)
            route.fulfill(status=500, json={"detail": "Synthetic outage"})
        else:
            route.continue_()

    page.route("**/api/v2/me", fail_once)
    reload(page)
    assert failures
    expect(page.get_by_text("Could not load your profile.", exact=False)).to_be_visible()
    # Without the person's ID nothing is read or written.
    assert places(page) == saved
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    workspace = page.get_by_label("Workspace", exact=True)
    expect(workspace).to_have_value(zulu)
    expect(page.get_by_role("button", name="Today", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert places(page) == saved
    reload(page)
    expect(workspace).to_have_value(zulu)


# Everything a person can choose on the page while the saved place still waits (FP-078).
CHOICES = {
    "Workspace": lambda page: page.locator("#workspace-select").select_option("Zulu synthetic"),
    "Today": lambda page: page.locator("#show-today").click(),
    "Work items, already open": lambda page: page.locator("#show-work").click(),
    "Calendar": lambda page: page.locator("#show-calendar").click(),
    "Private inbox": lambda page: page.locator("#show-inbox").click(),
    "Notes": lambda page: page.locator("#show-notes").click(),
    "Workspace access": lambda page: page.locator("#show-access").click(),
    "Manage access": lambda page: (lb.open_settings(page), page.locator("#manage-access").click()),
    "Your data": lambda page: (lb.open_settings(page), page.locator("#show-data").click()),
    "Work view": lambda page: page.locator("#work-view").select_option("due"),
    "Schedule by week": lambda page: (
        page.locator("#work-view").select_option("schedule"),
        page.locator("#schedule-week-toggle").click(),
    ),
    "Due soon": lambda page: page.locator("#work-quick-due").click(),
    "High priority": lambda page: page.locator("#work-quick-priority").click(),
    "Quick search": lambda page: (
        page.locator("#find-work").click(),
        page.locator("#quick-query").fill("synthetic"),
        page.get_by_role("button", name="Find items", exact=True).click(),
    ),
    "Project link": lambda page: (
        page.locator("#project-destinations").get_by_role("button", name="Garden").click()
    ),
    "Task status": lambda page: choose_filter(page, "#work-task-status", "completed"),
    "Task status, default again": lambda page: (
        choose_filter(page, "#work-task-status", "completed"),
        page.locator("#work-task-status").select_option("unfinished_work"),
    ),
    "Priority filter": lambda page: choose_filter(page, "#work-priority", "high"),
    "Sort by": lambda page: choose_filter(page, "#work-sort", "priority"),
    "Project filter": lambda page: choose_filter(page, "#work-project", "Garden"),
    "Group loaded items": lambda page: choose_filter(page, "#work-group", "status"),
    "Search work titles": lambda page: (
        lb.open_work_tools(page),
        page.locator("#work-search-title").fill("synthetic"),
        page.locator("#submit-work-search").click(),
    ),
    "Clear search": lambda page: (
        lb.open_work_tools(page),
        page.locator("#clear-work-search").click(),
    ),
}


def choose_filter(page, selector, option):
    lb.open_work_tools(page)
    page.locator(selector).select_option(option)


def shown(page):
    """What the person sees: the workspace, pressed views and layouts, and filter values."""
    return page.evaluate(
        """() => ({
          workspace: document.querySelector("#workspace-select").value,
          pressed: [...document.querySelectorAll("#workspace button[aria-pressed='true']")]
            .map(button => button.id),
          filters: ["view", "task-status", "priority", "sort", "project", "group", "search-title"]
            .map(name => document.querySelector("#work-" + name).value),
        })"""
    )


def test_an_explicit_choice_beats_the_place_still_waiting_to_reopen(login_browser):
    """A choice made before a failed profile load is retried must stay (FP-078)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    alpha, zulu = two_workspaces(page, origin, provider)
    session = json.loads(lb.fetch(page, "/api/v2/session")["text"])
    created = lb.fetch(
        page,
        f"/api/v2/workspaces/{alpha}/projects",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": session["csrf_token"]},
        body=json.dumps({"name": "Garden"}),
    )
    assert created["status"] == 201
    (key,) = places(page)
    work = {"view": "private", "status": "", "priority": "low", "sort": "due"}
    saved = json.dumps({"workspace": zulu, "view": "notes", "work": work})
    outage = []

    def profile(route):
        if outage:
            route.fulfill(status=500, json={"detail": outage.pop()})
        else:
            route.continue_()

    page.route("**/api/v2/me", profile)

    def choose_then_refresh(choose):
        page.evaluate("([key, raw]) => localStorage.setItem(key, raw)", [key, saved])
        outage.append("Synthetic outage")
        reload(page)
        assert not outage
        expect(page.get_by_text("Could not load your profile.", exact=False)).to_be_visible()
        expect(page.locator("#work-project")).to_contain_text("Garden")
        assert shown(page)["workspace"] == alpha
        choose(page)
        before = shown(page)
        with page.expect_response("**/api/v2/me") as answered:
            page.locator("#refresh-workspaces").click()
        assert answered.value.status == 200
        lb.wait_for_workspace_list(page)
        return before, shown(page), json.loads(places(page)[key])["workspace"]

    replaced = []
    for name, choose in CHOICES.items():
        before, after, stored = choose_then_refresh(choose)
        if (after, stored) != (before, before["workspace"]):
            replaced.append(name)
    assert replaced == []

    # Looking around without choosing anything still reopens the saved place.
    def only_look(page):
        lb.open_work_tools(page)
        page.locator("#find-work").click()
        page.locator("#close-search").click()

    _, after, stored = choose_then_refresh(only_look)
    assert after["workspace"] == stored == zulu
    assert "show-notes" in after["pressed"]
    assert after["filters"][:4] == list(work.values())
