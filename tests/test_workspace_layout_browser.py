"""Workspace page layout: setup-only first run, work before invitations, compact filters (0079)."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

FILTERS = ("Task status", "Priority filter", "Sort by", "Project filter")


def views(page):
    return page.get_by_role("navigation", name="Workspace views")


def test_first_run_shows_only_setup_until_a_workspace_exists(login_browser):
    from playwright.sync_api import Route, expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    expect(page.locator("#first-run")).to_be_visible()
    expect(views(page)).to_be_hidden()
    for panel in ("#work-panel", "#inbox-panel", "#notes-panel", "#access-panel", "#data-panel"):
        expect(page.locator(panel)).to_be_hidden()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Create workspace", exact=True)).to_be_visible()

    workspace = lb.create_workspace_in_browser(page, origin, "Disposable workspace")
    expect(views(page)).to_be_visible()
    expect(page.get_by_role("button", name="Work items", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.get_by_text("No work items yet.", exact=True)).to_be_visible()

    # While a refresh is loading, the views stay visible (no flicker).
    held: list[Route] = []
    page.route(origin + "/api/v2/workspaces?limit=100", lambda route: held.append(route), times=1)
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)
    assert len(held) == 1
    expect(page.locator("#workspace-status")).to_have_text("Loading workspaces…")
    expect(views(page)).to_be_visible()
    held[0].continue_()
    expect(page.locator("#workspace-select")).to_have_value(workspace)
    expect(views(page)).to_be_visible()

    # Deleting the last workspace returns to the setup-only view.
    page.get_by_role("button", name="Your data", exact=True).click()
    page.get_by_label("Type Disposable workspace to confirm").fill("Disposable workspace")
    with page.expect_response(lambda r: r.url.endswith("/delete")) as deleted:
        page.get_by_role("button", name="Delete workspace permanently").click()
    assert deleted.value.status == 204
    expect(page.locator("#first-run")).to_be_visible()
    expect(views(page)).to_be_hidden()
    expect(page.locator("#data-panel")).to_be_hidden()
    expect(page.get_by_role("textbox", name="Workspace name")).to_be_focused()


def test_read_only_session_without_workspaces_hides_views(login_browser):
    from playwright.sync_api import expect

    page, _, origin, _, sign, _ = login_browser
    page.goto(origin + "/api/v2/test-login-browser")
    issued = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": "Bearer " + sign("reader", scope="flowpilot:read")},
    )
    assert issued["status"] == 201
    page.goto(origin + "/api/v2/workspace")
    expect(page.get_by_text("Create your first workspace to get started.")).to_be_visible()
    expect(views(page)).to_be_hidden()
    expect(page.locator("#work-panel")).to_be_hidden()


def boxes(page):
    return [page.get_by_label(name, exact=True).bounding_box() for name in FILTERS]


@pytest.mark.parametrize(
    "login_browser_context",
    [{"viewport": {"width": 1280, "height": 900}}, mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["1280", "360", "360-dark"],
)
def test_work_comes_before_invitations_and_filters_share_rows(login_browser, login_browser_context):
    from playwright.sync_api import expect

    page, context, origin, provider, _, _ = login_browser
    width = page.viewport_size["width"] if page.viewport_size else 1280
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Layout workspace")
    lb.seed_browser_work(page, workspace, ["Water the plants"])
    session = json.loads(lb.fetch(page, "/api/v2/session")["text"])
    created = lb.fetch(
        page,
        f"/api/v2/workspaces/{workspace}/projects",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": session["csrf_token"]},
        body=json.dumps({"name": "x" * 100}),
    )
    assert created["status"] == 201
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    row = page.locator("#work-items > li").filter(has_text="Water the plants")
    expect(row).to_be_visible()

    task = row.bounding_box()
    invitations = page.get_by_role("heading", name="Invitations", exact=True).bounding_box()
    assert task and invitations and task["y"] < invitations["y"]

    filters = boxes(page)
    assert all(filters)
    tops = [round(box["y"]) for box in filters if box]
    if width >= 1000:
        assert len(set(tops)) == 1, tops
    else:
        assert tops[0] == tops[1] and tops[2] == tops[3] and tops[0] < tops[2], tops

    project = page.get_by_role("button", name="Create project", exact=True).bounding_box()
    items = page.locator("#work-items").bounding_box()
    assert project and items and project["y"] > items["y"]

    page.get_by_label("Project filter", exact=True).select_option(label="x" * 100)
    mobile.check(page, f"layout {width}", width)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_reminder_toggle_shows_its_state(login_browser, scheme):
    page, _, origin, provider, _, _ = login_browser
    page.emulate_media(color_scheme=scheme)
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Reminder workspace")
    toggle = page.get_by_role("button", name="In-app reminders", exact=True)

    def colors():
        return page.evaluate(
            """() => ({
                toggle: getComputedStyle(document.querySelector("#toggle-reminders")).backgroundColor,
                surface: getComputedStyle(document.querySelector("#show-today")).backgroundColor,
                pressed: getComputedStyle(document.querySelector("#show-work")).backgroundColor,
            })"""
        )

    off = colors()
    assert toggle.get_attribute("aria-pressed") == "false"
    assert off["toggle"] == off["surface"] != off["pressed"]
    toggle.click()
    page.wait_for_function(
        "document.querySelector('#toggle-reminders').getAttribute('aria-pressed') === 'true'"
    )
    on = colors()
    assert on["toggle"] == on["pressed"] != on["surface"]
