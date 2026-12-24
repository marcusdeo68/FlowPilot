"""A notice near the top says an invitation is waiting (0107b)."""

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

ONE = "You have a pending invitation to a shared workspace."


def invite(pg, provider, names):
    """A teammate invites the browser's person to each named workspace."""
    from flowpilot_api.access import Role
    from flowpilot_api.membership_service import MembershipService, WorkspaceCreate
    from flowpilot_api.work_service import Principal

    memberships = MembershipService(pg[0])
    recipient = memberships.register_profile(Principal(provider, "new-browser-user")).id
    teammate = Principal(provider, "synthetic-teammate")
    made = []
    for name in names:
        workspace = memberships.create_workspace(teammate, WorkspaceCreate(name=name))
        made.append(
            (workspace.id, memberships.invite(teammate, workspace.id, recipient, role=Role.MEMBER))
        )
    return memberships, teammate, made


def revoke(memberships, teammate, made):
    workspace, invitation = made
    memberships.revoke_invitation(
        teammate, workspace, invitation.id, expected_version=invitation.version
    )


def notice(page):
    return page.locator("#invitation-notice")


@pytest.mark.parametrize("with_workspace", [False, True], ids=["no-workspace", "with-workspace"])
def test_notice_points_to_a_pending_invitation(login_browser, pg, with_workspace):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    invite(pg, provider, ["Synthetic book club"])
    lb.open_workspace(page, origin, provider)
    if with_workspace:
        lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    expect(notice(page)).to_be_visible()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_hidden()
    expect(page.locator("#invitation-notice-text")).to_have_text(ONE)
    # Not a live region: every workspace reload re-reads invitations.
    for selector in ("#invitation-notice", "#invitation-notice-text"):
        attributes = page.eval_on_selector(
            selector, "e => [e.getAttribute('role'), e.getAttribute('aria-live')]"
        )
        assert attributes == [None, None]
    page.get_by_role("button", name="Go to invitations", exact=True).click()
    heading = page.get_by_role("heading", name="Invitations", exact=True)
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()
    incoming = page.locator("#incoming-invitations")
    incoming.get_by_role("button", name="Accept invitation").click()
    expect(page.get_by_text("Invitation accepted.", exact=True)).to_be_visible()
    expect(notice(page)).to_be_hidden()


def test_notice_qualifies_a_full_page_of_invitations(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    invite(pg, provider, [f"Synthetic club {number}" for number in range(21)])
    lb.open_workspace(page, origin, provider)
    expect(page.locator("#incoming-invitations li")).to_have_count(20)
    expect(page.locator("#invitation-notice-text")).to_have_text(
        "You have at least 20 pending invitations to shared workspaces."
    )


def test_notice_counts_and_follows_decisions(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships, teammate, made = invite(pg, provider, ["Synthetic book club", "Synthetic choir"])
    lb.open_workspace(page, origin, provider)
    text = page.locator("#invitation-notice-text")
    expect(text).to_have_text("You have 2 pending invitations to shared workspaces.")
    lb.open_invitations(page)
    incoming = page.locator("#incoming-invitations")
    incoming.get_by_role("button", name="Decline invitation").first.click()
    expect(page.get_by_text("Invitation declined.", exact=True)).to_be_visible()
    expect(text).to_have_text(ONE)
    remaining = page.locator("#incoming-invitations li").first.inner_text()
    revoke(memberships, teammate, made[0] if "book club" in remaining else made[1])
    page.get_by_role("button", name="Refresh invitations", exact=True).click()
    expect(page.locator("#invitation-status")).to_have_text("No pending invitations.")
    expect(notice(page)).to_be_hidden()


def test_notice_hidden_without_invitations_or_when_loading_fails(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Quiet synthetic workspace")
    expect(page.locator("#invitation-status")).to_have_text("No pending invitations.")
    expect(notice(page)).to_be_hidden()
    lb.open_invitations(page)
    invite(pg, provider, ["Synthetic book club"])
    page.route(
        "**/api/v2/invitations?*",
        lambda route: route.fulfill(status=503, json={"detail": "Synthetic outage"}),
    )
    page.get_by_role("button", name="Refresh invitations", exact=True).click()
    expect(page.locator("#invitation-status")).to_have_text(
        "Could not load invitations. Try refreshing."
    )
    expect(notice(page)).to_be_hidden()
    page.unroute("**/api/v2/invitations?*")
    page.get_by_role("button", name="Refresh invitations", exact=True).click()
    expect(notice(page)).to_be_visible()


def test_notice_button_follows_the_invitations_panel_and_keeps_focus(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships, teammate, made = invite(pg, provider, ["Synthetic book club"])
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    go = page.get_by_role("button", name="Go to invitations", exact=True)
    expect(go).to_be_enabled()
    page.get_by_role("button", name="New task", exact=True).click()
    expect(go).to_be_disabled()
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(go).to_be_enabled()
    go.focus()
    revoke(memberships, teammate, made[0])
    # A DOM click does not move focus, so the notice hides while its button is focused.
    page.evaluate("() => document.querySelector('#refresh-invitations').click()")
    expect(notice(page)).to_be_hidden()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_focused()


def test_notice_stays_visible_while_the_sidebar_is_collapsed(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships, teammate, made = invite(pg, provider, ["Synthetic book club"])
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    views = page.get_by_role("navigation", name="Workspace views")
    go = page.get_by_role("button", name="Go to invitations", exact=True)
    page.get_by_role("button", name="Collapse sidebar", exact=True).click()
    expect(views).to_be_hidden()
    expect(notice(page)).to_be_in_viewport()
    expect(page.locator("#context-bar")).to_be_in_viewport()
    # The notice is a strip above the page, not a full-height column.
    assert page.locator(".app-sidebar").bounding_box()["height"] < 160
    mobile.run_axe(page, "invitation notice with the sidebar collapsed")
    go.click()
    expect(views).to_be_visible()
    expect(page.get_by_role("button", name="Collapse sidebar", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_focused()

    # Once the invitation is gone, a collapsed sidebar takes no space.
    page.get_by_role("button", name="Collapse sidebar", exact=True).click()
    go.focus()
    revoke(memberships, teammate, made[0])
    page.evaluate("() => document.querySelector('#refresh-invitations').click()")
    expect(notice(page)).to_be_hidden()
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_focused()
    page.get_by_role("button", name="Collapse sidebar", exact=True).click()
    expect(page.locator(".app-sidebar")).to_be_hidden()


@pytest.mark.parametrize(
    "login_browser_context",
    [mobile.MOBILE["360"], mobile.MOBILE_DARK],
    ids=["360", "360-dark"],
)
def test_notice_fits_mobile(login_browser, pg, login_browser_context):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    invite(pg, provider, ["Synthetic book club"])
    lb.open_workspace(page, origin, provider)
    width = login_browser_context["viewport"]["width"]
    expect(notice(page)).to_be_visible()
    mobile.check(page, "invitation notice on first run", width)

    lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    menu = page.locator("#workspace-menu")
    expect(menu).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#invitation-tools > summary")).to_be_hidden()
    page.get_by_role("button", name="Go to invitations", exact=True).click()
    expect(menu).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_role("heading", name="Invitations", exact=True)).to_be_focused()
    expect(page.locator("#incoming-invitations li")).to_have_count(1)
    mobile.check(page, "invitations opened through the notice", width)


def test_leaving_an_accepted_workspace_clears_the_accepted_message(login_browser, pg):
    """Found in the 2026-12-14 live pilot check: the message outlived the workspace."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    _, _, made = invite(pg, provider, ["Synthetic book club"])
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    lb.open_invitations(page)
    page.locator("#incoming-invitations").get_by_role("button", name="Accept invitation").click()
    feedback = page.locator("#invitation-feedback")
    expect(feedback).to_have_text("Invitation accepted.")
    expect(page.get_by_label("Workspace", exact=True)).to_have_value(str(made[0][0]))
    # Accepting reloads workspaces, then invitations; wait for both to settle.
    expect(page.locator("#invitation-status")).to_have_text("No pending invitations.")
    expect(feedback).to_have_text("Invitation accepted.")
    lb.open_settings(page)
    page.get_by_role("button", name="Your data", exact=True).click()
    page.get_by_role("button", name="Leave workspace…", exact=True).click()
    page.get_by_role("button", name="Confirm leaving", exact=True).click()
    expect(page.locator("#workspace-outcome")).to_contain_text("You left the workspace")
    expect(feedback).to_have_text("")


@pytest.mark.parametrize("answer", ["confirmed", "unconfirmed"])
@pytest.mark.parametrize("action", ["delete", "leave"])
def test_invitations_wait_while_a_workspace_is_deleted_or_left(login_browser, pg, action, answer):
    """Accepting meanwhile lost the answer and kept offering the gone workspace (FP-092)."""
    from flowpilot_api.work_service import Principal
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    memberships, _, made = invite(pg, provider, ["Synthetic book club", "Synthetic choir"])
    (club, joined), (choir, _) = made
    memberships.decide_invitation(
        Principal(provider, "new-browser-user"),
        joined.id,
        decision="accept",
        expected_version=joined.version,
    )
    lb.open_workspace(page, origin, provider)
    own = lb.create_workspace_in_browser(page, origin, "My synthetic workspace")
    gone = own if action == "delete" else str(club)
    selector = page.get_by_label("Workspace", exact=True)
    selector.select_option(gone)
    mobile.view(page, "Your data")
    if action == "delete":
        page.get_by_label("Type My synthetic workspace to confirm").fill("My synthetic workspace")
        confirm = page.get_by_role("button", name="Delete workspace permanently", exact=True)
    else:
        page.get_by_role("button", name="Leave workspace…", exact=True).click()
        confirm = page.get_by_role("button", name="Confirm leaving", exact=True)

    held, decisions = [], []
    url = origin + f"/api/v2/workspaces/{gone}/{action}"
    page.route(url, lambda route: held.append(route))
    page.on("request", lambda r: decisions.append(r.url) if r.url.endswith("/decision") else None)
    with page.expect_request(url):
        confirm.click()
    lb.open_invitations(page)
    accept = page.locator("#incoming-invitations").get_by_role("button", name="Accept invitation")
    accept.scroll_into_view_if_needed()
    expect(accept).to_be_in_viewport()
    # A real click where the button is. Playwright's own click would wait for the panel.
    box = accept.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.evaluate("() => true")
    assert decisions == []

    if answer == "confirmed":
        held[0].continue_()
        message = "The workspace was deleted." if action == "delete" else "You left the workspace."
        expect(page.locator("#workspace-outcome")).to_contain_text(message)
        expect(selector).to_be_focused()
        expect(selector.locator(f'option[value="{gone}"]')).to_have_count(0)
    else:
        held[0].fulfill(status=503)
        expect(page.locator("#data-feedback")).to_contain_text("Could not confirm")
        expect(selector).to_have_value(gone)

    # The invitation is still there, and works again.
    lb.open_invitations(page)
    accept.click()
    expect(page.locator("#invitation-feedback")).to_have_text("Invitation accepted.")
    expect(selector).to_have_value(str(choir))


def test_desktop_invitation_popover_dismisses_for_keyboard_navigation(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.set_viewport_size({"width": 1280, "height": 900})
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Popover keyboard")
    toggle = page.locator("#invitation-tools > summary")
    panel = page.locator("#invitations-panel")
    refresh = page.get_by_role("button", name="Refresh invitations", exact=True)
    toggle.focus()
    page.keyboard.press("Enter")
    expect(panel).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(toggle).to_be_focused()

    page.keyboard.press("Enter")
    refresh.focus()
    page.keyboard.press("Tab")
    expect(page.locator("#open-help")).to_be_focused()
    expect(panel).to_be_hidden()
