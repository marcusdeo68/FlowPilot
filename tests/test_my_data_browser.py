"""Your data in Chromium: download, permanent leave, last owner, and phone/axe checks."""

import json
from uuid import uuid4

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context


def join_team(page, origin, provider, pg):
    """Sign in, then become a member of a workspace someone else owns."""
    lb.open_workspace(page, origin, provider)
    own = lb.create_workspace_in_browser(page, origin, "Own workspace")
    me = json.loads(lb.fetch(page, "/api/v2/me")["text"])["id"]
    team, owner = uuid4(), uuid4()
    with pg[0].begin() as connection:
        connection.execute(
            text("INSERT INTO users (id, issuer, subject) VALUES (:id, :iss, 'team-owner')"),
            {"id": owner, "iss": provider},
        )
        connection.execute(
            text("INSERT INTO workspaces (id, name) VALUES (:id, 'Team workspace')"), {"id": team}
        )
        for user, role in ((owner, "owner"), (me, "member")):
            connection.execute(
                text("""INSERT INTO memberships (workspace_id, user_id, role)
                VALUES (:w, :u, :r)"""),
                {"w": team, "u": user, "r": role},
            )
    csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
    headers = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
    note = lb.fetch(
        page,
        f"/api/v2/workspaces/{team}/notes",
        method="POST",
        headers=headers,
        body=json.dumps({"body": "Team private note"}),
    )
    assert note["status"] == 201
    shared = lb.fetch(
        page,
        f"/api/v2/workspaces/{team}/work",
        method="POST",
        headers=headers,
        body=json.dumps(
            {"item": {"kind": "task", "title": "Team shared task"}, "visibility": "workspace"}
        ),
    )
    assert shared["status"] == 201
    page.reload()
    lb.wait_for_workspace_list(page)
    lb.open_navigation(page)
    page.get_by_label("Workspace", exact=True).select_option(str(team))
    return team, own, me


def test_download_and_leave_workspace(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    csp = []
    page.on(
        "console",
        lambda m: csp.append(m.text) if "Content Security Policy" in m.text else None,
    )
    team, own, me = join_team(page, origin, provider, pg)
    mobile.view(page, "Your data")
    expect(page.locator("#leave-summary")).to_contain_text("Leaving is permanent")
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download my data", exact=True).click()
    path = downloaded.value.path()
    document = json.loads(open(path, encoding="utf-8").read())
    assert downloaded.value.suggested_filename.startswith(f"flowpilot-export-{team}-")
    assert [note["body"] for note in document["notes"]] == ["Team private note"]
    assert [item["data"]["title"] for item in document["work"]] == ["Team shared task"]
    expect(page.locator("#data-feedback")).to_have_text("Your data was downloaded.")

    leave = page.get_by_role("button", name="Leave workspace…", exact=True)
    leave.click()
    expect(page.locator("#leave-confirm-heading")).to_be_focused()
    expect(page.locator("#leave-details")).to_contain_text("1 private note")
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(leave).to_be_focused()
    leave.click()
    with page.expect_response(lambda r: r.url.endswith("/leave")) as left:
        page.get_by_role("button", name="Confirm leaving", exact=True).click()
    assert left.value.status == 200
    selector = page.get_by_label("Workspace", exact=True)
    expect(page.locator("#workspace-status")).to_contain_text("You left the workspace")
    expect(selector).to_be_focused()
    expect(selector.locator(f'option[value="{team}"]')).to_have_count(0)
    expect(selector).to_have_value(own)
    with pg[0].connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM notes WHERE owner_id=:u"), {"u": me}
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM work_items WHERE workspace_id=:w"), {"w": team}
            ).scalar_one()
            == 1
        )
    assert csp == []


def test_last_owner_sees_why_they_cannot_leave(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Solo workspace")
    mobile.view(page, "Your data")
    expect(page.locator("#leave-summary")).to_contain_text("only owner")
    expect(page.get_by_role("button", name="Leave workspace…")).to_be_hidden()
    expect(page.get_by_role("button", name="Download my data")).to_be_visible()


@pytest.mark.parametrize("login_browser_context", [mobile.MOBILE["360"]], ids=["360"])
def test_your_data_fits_phones_and_passes_axe(login_browser, login_browser_context, pg):
    page, _, origin, provider, _, _ = login_browser
    join_team(page, origin, provider, pg)
    mobile.view(page, "Your data")
    page.get_by_role("button", name="Download my data").wait_for()
    mobile.check(page, "your data", 360)
    page.get_by_role("button", name="Leave workspace…", exact=True).click()
    page.locator("#leave-confirm-heading").wait_for()
    mobile.check(page, "leave confirm", 360)


def test_sole_owner_deletes_workspace_after_typing_its_name(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Disposable workspace")
    mobile.view(page, "Your data")
    delete = page.get_by_role("button", name="Delete workspace permanently")
    confirm = page.get_by_label("Type Disposable workspace to confirm")
    expect(delete).to_be_disabled()
    confirm.fill("Disposable")
    expect(delete).to_be_disabled()
    confirm.fill("Disposable workspace")
    expect(delete).to_be_enabled()
    mobile.run_axe(page, "delete confirmation")
    with page.expect_response(lambda r: r.url.endswith("/delete")) as deleted:
        delete.click()
    assert deleted.value.status == 204
    expect(page.locator("#workspace-status")).to_contain_text("The workspace was deleted.")
    expect(page.locator("#first-run")).to_be_visible()
    with pg[0].connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM workspaces WHERE id=:w"), {"w": workspace}
            ).scalar_one()
            == 0
        )


def test_member_cannot_delete_shared_workspace(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    join_team(page, origin, provider, pg)
    mobile.view(page, "Your data")
    expect(page.locator("#delete-summary")).to_contain_text("Only an owner can delete")
    expect(page.get_by_role("button", name="Delete workspace permanently")).to_be_hidden()


def ready_to_remove(page, action):
    """Open **Your data** and return the button that deletes or leaves, ready to press."""
    from playwright.sync_api import expect

    mobile.view(page, "Your data")
    if action == "leave":
        page.locator("#leave-workspace").click()
        confirm = page.locator("#confirm-leave")
    else:
        page.get_by_label("Type Disposable workspace to confirm").fill("Disposable workspace")
        confirm = page.locator("#delete-workspace")
    expect(confirm).to_be_enabled()
    return confirm


def press_and_hold(page, confirm, held, url):
    """Press the button with the keyboard; the caller answers the held request."""
    from playwright.sync_api import expect

    confirm.focus()
    with page.expect_request(url):
        page.keyboard.press("Enter")
    expect(confirm).to_be_disabled()
    return held[-1]


def removable(page, origin, provider, pg, action):
    if action == "leave":
        return str(join_team(page, origin, provider, pg)[0])
    lb.open_workspace(page, origin, provider)
    return lb.create_workspace_in_browser(page, origin, "Disposable workspace")


@pytest.mark.parametrize(
    ("action", "layout", "destination"),
    [
        ("delete", "desktop", "#refresh-workspaces"),
        ("leave", "desktop", "#refresh-workspaces"),
        ("leave", "phone", "#workspace-menu"),
        ("delete", "phone", "#workspace-menu"),
        ("delete", "collapsed", "#toggle-rail"),
        ("leave", "moved", "#open-help"),
        ("delete", "moved", "#open-help"),
    ],
)
def test_unconfirmed_removal_keeps_keyboard_focus(login_browser, pg, action, layout, destination):
    """The message says to refresh, so focus goes to that button or what opens it (FP-094)."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    if layout == "phone":
        page.set_viewport_size({"width": 360, "height": 560})
    elif layout == "collapsed":
        page.set_viewport_size({"width": 1280, "height": 600})
    workspace = removable(page, origin, provider, pg, action)
    confirm = ready_to_remove(page, action)
    if layout == "collapsed":
        page.locator("#toggle-rail").click()

    held = []
    url = f"{origin}/api/v2/workspaces/{workspace}/{action}"
    page.route(url, lambda route: held.append(route))
    answer = press_and_hold(page, confirm, held, url)
    target = page.locator(destination)
    if layout == "moved":
        target.focus()
        expect(target).to_be_focused()
    if layout == "collapsed":
        answer.abort()
    else:
        answer.fulfill(status=503)
    feedback = page.locator("#data-feedback")
    expect(feedback).to_contain_text("Refresh workspaces to check.")
    expect(confirm).to_be_enabled()
    expect(page.locator("#workspace-select")).to_have_value(workspace)
    expect(target).to_be_focused(timeout=2000)
    if layout != "moved":
        # Moving focus must not scroll away the only explanation of what happened.
        # Browsers scroll by whole pixels, so a fraction of one may be cut off.
        expect(feedback).to_be_in_viewport(ratio=0.95)
        if layout != "desktop":
            page.keyboard.press("Enter")
            expect(page.locator("#refresh-workspaces")).to_be_visible()
        with page.expect_request(origin + "/api/v2/workspaces?limit=100"):
            page.locator("#refresh-workspaces").press("Enter")
    assert len(held) == 1


@pytest.mark.parametrize("action", ["delete", "leave"])
def test_answered_removal_moves_focus_only_when_it_was_lost(login_browser, pg, action):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = removable(page, origin, provider, pg, action)
    if action == "delete":  # Another workspace stays, so the page keeps its controls in place.
        lb.create_workspace_in_browser(page, origin, "Kept workspace")
    held = []
    url = f"{origin}/api/v2/workspaces/{workspace}/{action}"
    page.route(url, lambda route: held.append(route))
    selector, help_link = page.locator("#workspace-select"), page.locator("#open-help")
    status = page.locator("#workspace-status")

    def answer(code, *, moved=False):
        lb.open_navigation(page)
        selector.select_option(workspace)  # After a 403 the page shows the other one.
        route = press_and_hold(page, ready_to_remove(page, action), held, url)
        if moved:
            help_link.focus()
        route.continue_() if code == 200 else route.fulfill(status=code)

    # 409: the details are loaded again, so reading starts at the top of Your data.
    for moved in (False, True):
        answer(409, moved=moved)
        expect(page.locator("#data-feedback")).to_contain_text("try again.")
        expect(page.locator("#data-actions")).to_be_visible()
        expect(page.locator("#leave-confirm")).to_be_hidden()
        expect(help_link if moved else page.locator("#data-heading")).to_be_focused()
    # 403: the page opens another view, so focus goes to the workspace chooser.
    for moved in (False, True):
        answer(403, moved=moved)
        expect(status).to_have_text("You no longer have access to that workspace.")
        expect(help_link if moved else selector).to_be_focused()
    page.set_viewport_size({"width": 360, "height": 740})
    answer(403)
    expect(page.locator("#work-panel")).to_be_visible()
    expect(page.locator("#workspace-menu")).to_be_focused()
    page.set_viewport_size({"width": 1280, "height": 720})
    answer(200, moved=True)
    message = "The workspace was deleted." if action == "delete" else "You left the workspace."
    expect(status).to_contain_text(message)
    expect(help_link).to_be_focused()
    assert len(held) == 6


@pytest.mark.parametrize("action", ["delete", "leave"])
@pytest.mark.parametrize("reload_fails", [False, True], ids=["none-left", "reload-fails"])
def test_removal_moves_focus_from_a_menu_button_that_goes_away(
    login_browser, pg, action, reload_fails
):
    """Without a workspace to show, only CSS hides **Menu**, and the name box is next."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    page.set_viewport_size({"width": 360, "height": 560})
    if action == "leave":
        team, own, _ = join_team(page, origin, provider, pg)
        workspace = str(team)
        if not reload_fails:  # Leave the shared workspace as the last one.
            path = f"/api/v2/workspaces/{own}"
            version = json.loads(lb.fetch(page, path + "/my-data")["text"])["membership_version"]
            csrf = json.loads(lb.fetch(page, "/api/v2/session")["text"])["csrf_token"]
            deleted = lb.fetch(
                page,
                path + "/delete",
                method="POST",
                headers={"Content-Type": "application/json", "X-CSRF-Token": csrf},
                body=json.dumps({"expected_version": version, "confirm_name": "Own workspace"}),
            )
            assert deleted["status"] == 204
            page.reload()
            lb.wait_for_workspace_list(page)
    else:
        workspace = removable(page, origin, provider, pg, action)
    held = []
    url = f"{origin}/api/v2/workspaces/{workspace}/{action}"
    page.route(url, lambda route: held.append(route))
    route = press_and_hold(page, ready_to_remove(page, action), held, url)
    if reload_fails:
        listing = origin + "/api/v2/workspaces?limit=100"
        page.route(listing, lambda route: route.fulfill(status=503))
    menu = page.locator("#workspace-menu")
    menu.focus()
    expect(menu).to_be_focused()
    route.continue_()
    message = "The workspace was deleted." if action == "delete" else "You left the workspace."
    expect(page.locator("#workspace-status")).to_contain_text(message)
    expect(menu).to_be_hidden()
    expect(page.locator("#workspace-name")).to_be_focused()


@pytest.mark.parametrize("reload_fails", [False, True], ids=["none-left", "reload-fails"])
def test_removal_keeps_focus_on_help_when_the_account_menu_moves(login_browser, pg, reload_fails):
    """Without a workspace to show, the account menu moves from the sidebar to the header."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    workspace = removable(page, origin, provider, pg, "delete")
    held = []
    url = f"{origin}/api/v2/workspaces/{workspace}/delete"
    page.route(url, lambda route: held.append(route))
    route = press_and_hold(page, ready_to_remove(page, "delete"), held, url)
    if reload_fails:
        listing = origin + "/api/v2/workspaces?limit=100"
        page.route(listing, lambda route: route.fulfill(status=503))
    page.locator("#open-help").focus()
    route.continue_()
    expect(page.locator("#workspace-status")).to_contain_text("The workspace was deleted.")
    expect(page.locator("header #open-help")).to_be_focused()


@pytest.mark.parametrize("action", ["delete", "leave"])
def test_an_immediate_failure_does_not_leave_focus_on_the_button(login_browser, pg, action):
    """The answer arrives before the browser has taken focus off the disabled button."""
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    removable(page, origin, provider, pg, action)
    confirm = ready_to_remove(page, action)
    page.evaluate(
        """action => {
            const send = window.fetch;
            window.fetch = (url, options) => String(url).endsWith("/" + action)
                ? Promise.resolve(new Response(null, {status: 503})) : send(url, options);
        }""",
        action,
    )
    confirm.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#data-feedback")).to_contain_text("Refresh workspaces to check.")
    expect(page.locator("#refresh-workspaces")).to_be_focused()


@pytest.mark.parametrize("case", ["failure", "menu goes away"])
def test_focus_recovery_works_in_browsers_without_check_visibility(login_browser, pg, case):
    """Older Safari lacks checkVisibility(); calling it broke task actions too (0147)."""
    page = login_browser[0]
    page.add_init_script("delete Element.prototype.checkVisibility")
    if case == "failure":
        test_unconfirmed_removal_keeps_keyboard_focus(
            login_browser, pg, "delete", "moved", "#open-help"
        )
    else:
        test_removal_moves_focus_from_a_menu_button_that_goes_away(
            login_browser, pg, action="delete", reload_fails=False
        )
    assert page.evaluate("'checkVisibility' in Element.prototype") is False
