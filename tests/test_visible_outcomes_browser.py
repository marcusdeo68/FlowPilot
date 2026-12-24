"""Leaving, deleting or losing a workspace is said once, where it can be seen (0151)."""

import json

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from test_my_data_browser import press_and_hold, ready_to_remove, removable

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

SIZES = {
    "phone": (390, 844),
    "small": (360, 740),
    "short": (360, 560),
    "collapsed": (768, 1024),
    "desktop": (1440, 900),
}
MESSAGES = {
    "delete": "The workspace was deleted.",
    "leave": "You left the workspace. Your private notes and items there were deleted.",
    "denied": "You no longer have access to that workspace.",
}


def record_status(page):
    """Keep every text put into a status region from now on: what a screen reader is given."""
    page.evaluate(
        """() => {
            window.said = [];
            new MutationObserver(records => {
                for (const { target } of records) {
                    const region = target.closest?.("[role=status]");
                    if (region?.textContent) window.said.push(region.textContent);
                }
            }).observe(document.body, { childList: true, subtree: true });
        }"""
    )


def expect_outcome(page, message):
    """It is on the screen, in one place, was announced once and lies over no control."""
    from playwright.sync_api import expect

    outcome = page.get_by_text(message, exact=True)
    expect(outcome).to_have_count(1)
    expect(outcome).to_be_visible()
    expect(outcome).to_have_role("status")
    expect(outcome).to_be_in_viewport(ratio=0.95)
    said = page.evaluate("text => window.said.filter(said => said.includes(text))", message)
    assert said == [message]
    covered = outcome.evaluate(
        """node => {
            const own = node.getBoundingClientRect();
            return [...document.querySelectorAll("a, button, input, select, summary, textarea")]
                .filter(control => control.checkVisibility({ visibilityProperty: true }))
                .filter(control => {
                    const box = control.getBoundingClientRect();
                    return box.width && box.left < own.right && box.right > own.left
                        && box.top < own.bottom && box.bottom > own.top;
                }).map(control => control.id || control.textContent.trim());
        }"""
    )
    assert covered == []
    return outcome


def remove(page, origin, provider, pg, action, layout, *, keep=True, reload_fails=False):
    """Delete, leave or be refused, with the workspace controls closed as the layout has them."""
    asked = "delete" if action == "denied" else action
    page.set_viewport_size(dict(zip(("width", "height"), SIZES[layout], strict=True)))
    workspace = removable(page, origin, provider, pg, asked)
    if keep and asked == "delete":
        lb.create_workspace_in_browser(page, origin, "Kept workspace")
        lb.open_navigation(page)
        page.locator("#workspace-select").select_option(workspace)
    confirm = ready_to_remove(page, asked)
    if layout == "collapsed":
        page.locator("#toggle-rail").click()
    held = []
    url = f"{origin}/api/v2/workspaces/{workspace}/{asked}"
    page.route(url, lambda route: held.append(route))
    route = press_and_hold(page, confirm, held, url)
    if reload_fails:
        listing = origin + "/api/v2/workspaces?limit=100"
        page.route(listing, lambda route: route.fulfill(status=503))
    record_status(page)
    route.fulfill(status=403) if action == "denied" else route.continue_()


@pytest.mark.parametrize("layout", ["phone", "collapsed", "desktop"])
@pytest.mark.parametrize("action", ["delete", "leave", "denied"])
def test_the_outcome_shows_in_every_layout_until_the_person_moves_on(
    login_browser, pg, action, layout
):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    remove(page, origin, provider, pg, action, layout)
    outcome = expect_outcome(page, MESSAGES[action])
    if layout != "desktop":  # The controls that used to hold the message are closed.
        expect(page.locator("#workspace-status")).to_be_hidden()
    if action != "denied":  # A refused workspace can still be listed until the next reload.
        gone = "Team workspace" if action == "leave" else "Disposable workspace"
        assert gone not in page.locator("body").inner_text()
    # Working in the workspace that opened leaves it there.
    page.get_by_role("button", name="New task", exact=True).click()
    page.locator("#task-title").fill("Synthetic task")
    page.locator("#save-task").click()
    expect(page.locator("#work-items li")).to_have_count(1)
    expect(outcome).to_be_visible()
    # Opening another view is moving on.
    if layout == "collapsed":
        page.locator("#toggle-rail").click()
    lb.open_navigation(page)
    page.locator("#show-notes").click()
    expect(page.locator("#notes-panel")).to_be_visible()
    expect(outcome).to_have_count(0)


@pytest.mark.parametrize("layout", ["phone", "short", "collapsed", "desktop"])
@pytest.mark.parametrize("reload_fails", [False, True], ids=["none-left", "reload-fails"])
def test_the_outcome_shows_without_a_workspace_to_open(login_browser, pg, layout, reload_fails):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    remove(
        page, origin, provider, pg, "delete", layout, keep=reload_fails, reload_fails=reload_fails
    )
    outcome = expect_outcome(page, MESSAGES["delete"])
    expect(page.locator("#workspace-name")).to_be_focused()
    expect(page.locator("#workspace-name")).to_be_in_viewport()
    expect(page.locator("#create-status")).to_have_text("")  # Not "Workspace created."
    # What to do next is said separately, beside the controls it is about.
    after = "Could not load" if reload_fails else "Create your first"
    expect(page.locator("#workspace-status")).to_contain_text(after)
    expect(page.locator("#workspace-status")).to_be_visible()
    page.unroute_all()
    page.locator("#refresh-workspaces").click()
    expect(outcome).to_have_count(0)


def test_choosing_another_workspace_or_a_filter_ends_the_outcome(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    outcome = page.locator("#workspace-outcome")
    remove(page, origin, provider, pg, "denied", "desktop")
    expect(outcome).to_have_text(MESSAGES["denied"])
    other = page.locator("#workspace-select option:not(:checked)").first.get_attribute("value")
    page.locator("#workspace-select").select_option(other)
    expect(outcome).to_have_text("")
    page.unroute_all()
    ready_to_remove(page, "delete").click()
    expect(outcome).to_have_text(MESSAGES["delete"])
    page.locator("#work-view").select_option("due")
    expect(outcome).to_have_text("")


def test_an_ended_session_clears_the_outcome(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    remove(page, origin, provider, pg, "leave", "desktop")
    outcome = expect_outcome(page, MESSAGES["leave"])
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.get_by_text("You are signed out.", exact=True)).to_be_visible()
    expect(outcome).to_have_count(0)


@pytest.mark.parametrize("others", [False, True], ids=["first", "another"])
def test_an_accepted_workspace_that_cannot_be_opened_is_not_a_first_run(login_browser, pg, others):
    """The text "Create your first workspace" contradicted "Invitation accepted." (FP-095)."""
    from playwright.sync_api import expect
    from test_invitation_notice_browser import invite

    page, _, origin, provider, _, _ = login_browser
    _, _, made = invite(pg, provider, ["Synthetic book club"])
    joined = str(made[0][0])
    lb.open_workspace(page, origin, provider)
    lb.wait_for_workspace_list(page)
    if others:
        lb.create_workspace_in_browser(page, origin, "Own workspace")
    listing = origin + "/api/v2/workspaces?limit=100"
    listed = json.loads(lb.fetch(page, "/api/v2/workspaces?limit=100")["text"])
    page.route(listing, lambda route: route.fulfill(json=listed))
    page.route(f"{origin}/api/v2/workspaces/{joined}", lambda route: route.fulfill(status=503))
    lb.open_invitations(page)
    page.locator("#incoming-invitations").get_by_role("button", name="Accept invitation").click()
    status, feedback = page.locator("#workspace-status"), page.locator("#invitation-feedback")
    expect(status).to_have_text(
        "Could not open the workspace you joined. Refresh workspaces to try again."
    )
    expect(status).to_be_visible()
    expect(feedback).to_have_text("Invitation accepted.")
    expect(page.locator("#first-run")).to_be_hidden()
    # Refreshing does what the message says.
    page.unroute_all()
    page.locator("#refresh-workspaces").click()
    expect(page.locator(f'#workspace-select option[value="{joined}"]')).to_be_attached()
    expect(status).to_have_text("")
    # Later the shared workspace is gone: a real first run, with no stale "accepted" beside it.
    if not others:
        page.route(listing, lambda route: route.fulfill(json=[]))
        page.route(f"{origin}/api/v2/workspaces/{joined}", lambda r: r.fulfill(status=404))
        page.locator("#refresh-workspaces").click()
        expect(status).to_have_text("Create your first workspace to get started.")
        expect(feedback).to_have_text("")
        expect(page.locator("#first-run")).to_be_visible()


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_the_outcome_fits_phones_and_passes_axe(login_browser, login_browser_context, pg):
    page, _, origin, provider, _, _ = login_browser
    remove(page, origin, provider, pg, "leave", "small")
    expect_outcome(page, MESSAGES["leave"])
    mobile.check(page, "after leaving", 360)
