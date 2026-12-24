"""Workspace layout, disclosure controls, and refresh recovery."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from browser_routing import keep_interception_on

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
    expect(page.locator("#invitation-tools > summary")).to_be_visible()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_hidden()
    lb.open_invitations(page)
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_visible()
    page.locator("#invitation-tools > summary").click()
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
    lb.open_settings(page)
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
def test_work_keeps_a_compact_filter_trigger(login_browser, login_browser_context):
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
    page.reload()
    row = page.locator("#work-items > li").filter(has_text="Water the plants")
    expect(row).to_be_visible()

    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_hidden()
    trigger = page.locator("#work-tools > summary")
    expect(trigger).to_have_accessible_name("Filters & search")
    bounds = trigger.bounding_box()
    assert bounds and 44 <= bounds["width"] <= 56 and 44 <= bounds["height"] <= 56
    expect(page.get_by_label("Priority filter", exact=True)).to_be_hidden()

    lb.open_work_tools(page)
    filters = boxes(page)
    assert all(filters)
    tops = [round(box["y"]) for box in filters if box]
    if width >= 1000:
        assert len(set(tops)) == 1, tops
    else:
        assert tops[0] == tops[1] and tops[2] == tops[3] and tops[0] < tops[2], tops

    page.get_by_label("Project filter", exact=True).select_option(label="x" * 100)
    mobile.check(page, f"filters {width}", width)
    trigger.click()
    expect(page.locator("#create-project input")).to_be_hidden()
    page.locator("#project-tools summary").click()
    project = page.get_by_role("button", name="Create project", exact=True).bounding_box()
    items = page.locator("#work-items").bounding_box()
    assert project and items and project["y"] > items["y"]

    mobile.check(page, f"layout {width}", width)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_reminder_toggle_shows_its_state(login_browser, scheme):
    page, _, origin, provider, _, _ = login_browser
    page.emulate_media(color_scheme=scheme)
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Reminder workspace")
    lb.open_settings(page)
    toggle = page.get_by_role("button", name="In-app reminders", exact=True)

    def colors():
        # The layout switch shows what a pressed and an unpressed toggle look like.
        return page.evaluate(
            """() => {
                const read = selector => {
                    const style = getComputedStyle(document.querySelector(selector));
                    return [style.backgroundColor, style.color];
                };
                return {
                    toggle: read("#toggle-reminders"),
                    pressed: read("#schedule-list[aria-pressed=true]"),
                    unpressed: read("#schedule-week-toggle[aria-pressed=false]"),
                    surface: read("#task-editor"),
                };
            }"""
        )

    off = colors()
    assert toggle.get_attribute("aria-pressed") == "false"
    assert off["toggle"] == off["unpressed"] != off["pressed"]
    assert off["pressed"][0] != off["surface"][0]
    toggle.click()
    page.wait_for_function(
        "() => document.querySelector('#toggle-reminders').getAttribute('aria-pressed') === 'true'"
    )
    on = colors()
    assert on["toggle"] == on["pressed"] != on["unpressed"]


def hold_next_list(page, origin):
    held = []
    page.route(origin + "/api/v2/workspaces?limit=100", lambda route: held.append(route), times=1)
    return held


def wait_for(page, held):
    for _ in range(200):
        if held:
            return held[0]
        page.wait_for_timeout(50)
    raise AssertionError("the workspace list request was not sent")


def test_views_stay_hidden_while_the_first_list_loads(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    held = hold_next_list(page, origin)
    lb.go_to_provider(page, provider)
    page.get_by_role("link", name="Return to FlowPilot").click()
    page.get_by_role("button", name="Continue sign-in").click()
    route = wait_for(page, held)
    expect(page.locator("#workspace-status")).to_have_text("Loading workspaces…")
    expect(views(page)).to_be_hidden()
    expect(page.locator("#work-panel")).to_be_hidden()
    route.continue_()
    expect(page.locator("#first-run")).to_be_visible()
    expect(views(page)).to_be_hidden()


@pytest.mark.parametrize("registered", [True, False], ids=["registered", "unregistered"])
def test_a_failed_refresh_keeps_the_setup_and_invitation_controls(login_browser, registered):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.open_invitations(page)
    register = page.get_by_role("button", name="Register profile", exact=True)
    copy = page.get_by_role("button", name="Copy user ID", exact=True)
    if registered:
        register.click()
        expect(copy).to_be_visible()
        control, absent, control_id = copy, register, "#copy-user-id"
    else:
        expect(register).to_be_visible()
        control, absent, control_id = register, copy, "#register-profile"
    expect(page.locator("#first-run")).to_be_visible()

    def refresh_and_fail(control, absent, control_id, welcome):
        held = hold_next_list(page, origin)
        page.get_by_role("button", name="Refresh workspaces", exact=True).click()
        route = wait_for(page, held)
        # While the list reloads, the setup and invitation controls stay on screen.
        # The section is inert meanwhile (no invitation changes during a reload), which
        # removes it from the accessibility tree, so check the element by ID.
        expect(page.locator("#workspace-status")).to_have_text("Loading workspaces…")
        if welcome:
            expect(page.locator("#first-run")).to_be_visible()
        expect(page.locator("#invitations-panel")).to_have_js_property("inert", True)
        expect(page.locator(control_id)).to_be_visible()
        route.fulfill(status=503, json={"detail": "Unavailable"})
        expect(page.locator("#workspace-status")).to_have_text("Could not load workspaces.")
        expect(control).to_be_visible()
        expect(absent).to_be_hidden()
        expect(views(page)).to_be_hidden()

    refresh_and_fail(control, absent, control_id, welcome=True)
    expect(page.locator("#first-run")).to_be_visible()

    # A workspace whose refresh fails also hides the views (its select is empty).
    # Creating a workspace registers the profile, so Copy user ID is the control now.
    lb.create_workspace_in_browser(page, origin, "Refresh workspace")
    expect(views(page)).to_be_visible()
    lb.open_invitations(page)
    refresh_and_fail(copy, register, "#copy-user-id", welcome=False)


def test_deleting_the_last_workspace_reports_a_failed_reload(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Last workspace")
    lb.open_settings(page)
    page.get_by_role("button", name="Your data", exact=True).click()
    page.get_by_label("Type Last workspace to confirm").fill("Last workspace")
    held = hold_next_list(page, origin)
    page.get_by_role("button", name="Delete workspace permanently").click()
    wait_for(page, held).fulfill(status=503, json={"detail": "Unavailable"})
    expect(page.locator("#workspace-outcome")).to_have_text("The workspace was deleted.")
    expect(page.locator("#workspace-status")).to_have_text("Could not load workspaces.")
    expect(page.locator("#workspace-status")).to_be_visible()
    expect(views(page)).to_be_hidden()
    expect(page.locator("#data-panel")).to_be_hidden()


def test_a_first_workspace_after_losing_access_opens_on_work_items(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Gone workspace")
    page.get_by_role("button", name="Notes", exact=True).click()
    expect(page.locator("#notes-panel")).to_be_visible()
    # Elsewhere (another tab), the workspace is deleted.
    summary = lb.fetch(page, f"/api/v2/workspaces/{workspace}/my-data")
    assert summary["status"] == 200
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    deleted = lb.fetch(
        page,
        f"/api/v2/workspaces/{workspace}/delete",
        method="POST",
        headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body=json.dumps(
            {
                "expected_version": json.loads(summary["text"])["membership_version"],
                "confirm_name": "Gone workspace",
            }
        ),
    )
    assert deleted["status"] == 204
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    expect(page.locator("#first-run")).to_be_visible()
    expect(views(page)).to_be_hidden()
    lb.create_workspace_in_browser(page, origin, "Fresh workspace")
    expect(page.get_by_role("button", name="Work items", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.locator("#work-panel")).to_be_visible()
    expect(page.locator("#notes-panel")).to_be_hidden()


@pytest.mark.parametrize("outcome", ["accepted", "revoked"])
def test_a_decided_invitation_does_not_return_when_the_reload_fails(login_browser, outcome):
    from playwright.sync_api import expect

    page, context, origin, provider, sign, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Shared workspace")
    page.get_by_role("button", name="Workspace access", exact=True).click()
    panel = page.get_by_role("region", name="Workspace access", exact=True)
    outgoing = panel.get_by_role("list", name="Pending invitations", exact=True)

    browser = context.browser
    assert browser is not None
    recipient_context = browser.new_context()
    keep_interception_on(recipient_context)
    try:
        recipient = recipient_context.new_page()
        recipient.goto(origin + "/api/v2/test-login-browser")
        issued = lb.fetch(
            recipient,
            "/api/v2/session",
            method="POST",
            headers={"Authorization": f"Bearer {sign('synthetic-teammate')}"},
        )
        assert issued["status"] == 201
        recipient.goto(origin + "/api/v2/workspace")
        lb.open_invitations(recipient)
        recipient.get_by_role("button", name="Register profile", exact=True).click()
        expect(recipient.get_by_text("Profile registered.", exact=True)).to_be_visible()
        teammate_id = recipient.locator("#invitation-user-id").inner_text()
        panel.get_by_label("Registered user ID", exact=True).fill(teammate_id)
        panel.get_by_role("button", name="Send invitation", exact=True).click()
        expect(outgoing.get_by_role("listitem")).to_contain_text(teammate_id)
        incoming = recipient.get_by_role("list", name="Incoming invitations", exact=True)
        recipient.get_by_role("button", name="Refresh invitations", exact=True).click()
        expect(incoming.get_by_text("Shared workspace", exact=True)).to_be_visible()
        if outcome == "revoked":
            outgoing.get_by_role("button", name="Revoke invitation", exact=True).click()
            expect(outgoing.get_by_role("listitem")).to_have_count(0)

        # The decision is settled (accepted, or rejected as changed), then the
        # workspace list fails. The decided invitation must not stay actionable.
        held = hold_next_list(recipient, origin)
        incoming.get_by_role("button", name="Accept invitation", exact=True).click()
        wait_for(recipient, held).fulfill(status=503, json={"detail": "Unavailable"})
        expect(recipient.locator("#workspace-status")).to_have_text("Could not load workspaces.")
        expect(recipient.locator("#invitation-feedback")).to_have_text(
            "Invitation accepted."
            if outcome == "accepted"
            else "This invitation changed or is no longer available."
        )
        expect(recipient.locator("#invitation-status")).to_have_text("No pending invitations.")
        expect(incoming.get_by_role("button", name="Accept invitation")).to_have_count(0)
        expect(recipient.get_by_role("button", name="Copy user ID", exact=True)).to_be_visible()
    finally:
        recipient_context.close()


@pytest.mark.parametrize("reload", ["last", "failed"])
def test_removing_your_own_access_reports_it_when_the_panel_hides(login_browser, pg, reload):
    from uuid import UUID

    from flowpilot_api.membership_service import MembershipService, WorkspaceCreate
    from flowpilot_api.work_service import Principal
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships = MembershipService(pg[0])
    owner = Principal(provider, "new-browser-user")
    teammate = Principal(provider, "second-synthetic-owner")
    memberships.create_workspace(teammate, WorkspaceCreate(name="Teammate registration"))
    teammate_id = memberships.profile(teammate).id
    lb.open_workspace(page, origin, provider)
    if reload == "failed":
        lb.create_workspace_in_browser(page, origin, "A remaining workspace")
    departing = lb.create_workspace_in_browser(page, origin, "B departing workspace")
    from flowpilot_api.access import Role

    memberships.add_member(owner, UUID(departing), teammate_id, role=Role.OWNER)
    page.get_by_role("button", name="Workspace access", exact=True).click()
    own = page.get_by_role("list", name="Members", exact=True).get_by_role("listitem")
    own = own.filter(has_text="(you)")
    expect(own).to_be_visible()
    held = hold_next_list(page, origin)
    page.once("dialog", lambda dialog: dialog.accept())
    own.get_by_role("button", name="Remove access").click()
    route = wait_for(page, held)
    if reload == "failed":
        route.fulfill(status=503, json={"detail": "Unavailable"})
        expected = "Could not load workspaces."
    else:
        route.continue_()
        expected = "Create your first workspace to get started."
    expect(page.locator("#workspace-outcome")).to_have_text("Access removed.")
    expect(page.locator("#workspace-outcome")).to_be_in_viewport()
    expect(page.locator("#workspace-status")).to_have_text(expected)
    expect(page.locator("#access-panel")).to_be_hidden()
    expect(views(page)).to_be_hidden()
    expect(page.get_by_role("textbox", name="Workspace name")).to_be_focused()
