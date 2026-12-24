"""Names in Chromium (0149): choose your own, read the others', and never mistake one for the ID."""

import re

import pytest
import test_login_browser as lb
import test_mobile_accessibility_browser as mobile
from flowpilot_api.access import Role
from flowpilot_api.display_names import INVALID_NAME, NameChange
from flowpilot_api.identity import Principal
from flowpilot_api.membership_service import MembershipService, WorkspaceCreate
from sqlalchemy import text

pytestmark = [pytest.mark.browser, pytest.mark.postgres]

login_browser = lb.login_browser
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context

ME = "new-browser-user"
HEBREW = "\u05d3\u05e0\u05d4 \u05dc\u05d5\u05d9"
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Team:
    """A workspace of the synthetic owner, filled through the service."""

    def __init__(self, engine, provider, name="Street fair"):
        self.engine = engine
        self.provider = provider
        self.service = MembershipService(engine)
        self.owner = Principal(provider, "synthetic-owner")
        self.ids = {"synthetic-owner": self.service.register_profile(self.owner).id}
        workspace = self.service.create_workspace(self.owner, WorkspaceCreate(name=name))
        self.id = workspace.id

    def add(self, subject, name=None, role=Role.MEMBER):
        principal = Principal(self.provider, subject)
        self.ids[subject] = self.service.register_profile(principal).id
        self.name(subject, name)
        return self.service.add_member(self.owner, self.id, self.ids[subject], role=role)

    def name(self, subject, name):
        self.service.set_name(Principal(self.provider, subject), NameChange(name=name))

    def remove(self, subject, version=1):
        self.service.change_member(
            self.owner,
            self.id,
            self.ids[subject],
            role=Role.MEMBER,
            active=False,
            expected_version=version,
        )


def code(user_id):
    return "ID " + str(user_id)[:8]


def show_access(page):
    lb.wait_for_workspace_list(page)
    mobile.view(page, "Workspace access")


def rows(page, name):
    listing = page.get_by_role("list", name=name, exact=True)
    return listing.get_by_role("listitem")


def name_box(page):
    return page.get_by_role("textbox", name="Your name (optional)", exact=True)


def save_name(page, value):
    lb.open_invitations(page)
    name_box(page).fill(value)
    page.get_by_role("button", name="Save name", exact=True).click()


def test_choose_change_and_remove_your_name(login_browser):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "My own")
    signed_in = page.locator("#signed-in-account")
    feedback = page.locator("#name-feedback")
    expect(signed_in).to_have_text(f"Signed in as {ME}")
    lb.open_invitations(page)
    expect(name_box(page)).to_have_value("")
    remove = page.get_by_role("button", name="Remove name", exact=True)
    expect(remove).to_be_hidden()
    # Enter saves, and the page shows the name as the server stored it.
    name_box(page).fill("  Ana   Mar\u00eda ")
    name_box(page).press("Enter")
    expect(feedback).to_have_text("Name saved.")
    expect(name_box(page)).to_have_value("Ana Mar\u00eda")
    expect(name_box(page)).to_be_focused()
    expect(signed_in).to_have_text("Signed in as Ana Mar\u00eda")
    page.reload()
    lb.wait_for_workspace_list(page)
    expect(signed_in).to_have_text("Signed in as Ana Mar\u00eda")

    # Refused: the server's fixed text, and what was typed stays for correcting.
    save_name(page, "ana@example.com")
    expect(feedback).to_have_text(INVALID_NAME)
    expect(name_box(page)).to_have_value("ana@example.com")
    expect(name_box(page)).to_have_attribute("aria-invalid", "true")
    expect(signed_in).to_have_text("Signed in as Ana Mar\u00eda")

    # Leaving the open form for a view: closing it moves the rail, yet the click lands.
    # Then Workspace access names the account and leads back to the same form.
    page.get_by_role("button", name="Workspace access", exact=True).click()
    expect(page.locator("#invitation-tools")).not_to_have_attribute("open", "")
    profile = page.locator("#access-profile")
    expect(profile).to_contain_text("Ana Mar\u00eda")
    expect(page.locator("#access-account")).to_have_text(ME)
    page.get_by_role("button", name="Change name", exact=True).click()
    expect(name_box(page)).to_be_focused()
    save_name(page, "Ana")
    expect(feedback).to_have_text("Name saved.")
    expect(name_box(page)).not_to_have_attribute("aria-invalid", "true")
    expect(page.locator("#access-name")).to_have_text("Ana")
    expect(rows(page, "Members").locator("bdi")).to_have_text(["Ana"])
    remove.click()
    expect(feedback).to_have_text("Name removed.")
    expect(name_box(page)).to_have_value("")
    expect(name_box(page)).to_be_focused()
    expect(remove).to_be_hidden()
    expect(signed_in).to_have_text(f"Signed in as {ME}")
    expect(page.locator("#access-name")).to_have_text("Not set")
    expect(rows(page, "Members")).to_contain_text("No name yet")
    # An empty box says so instead of pretending to save.
    page.get_by_role("button", name="Save name", exact=True).click()
    expect(feedback).to_have_text("Enter a name first.")


@pytest.mark.parametrize("role", [Role.OWNER, Role.MEMBER, Role.OBSERVER])
def test_everyone_in_the_workspace_sees_names_with_ids(login_browser, pg, role):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    team = Team(pg[0], provider)
    team.name("synthetic-owner", "Ana")
    team.add("second", "Ana")
    team.add("third")
    team.add("gone", "Former Member")
    team.remove("gone")
    team.add(ME, "Me Myself", role)
    lb.open_workspace(page, origin, provider)
    show_access(page)
    owner = role == Role.OWNER
    people = rows(page, "Members" if owner else "People")
    expect(people).to_have_count(5 if owner else 4)
    for subject, name in (("synthetic-owner", "Ana"), ("second", "Ana"), ("third", "No name yet")):
        line = people.filter(has_text=str(team.ids[subject])[:8])
        expect(line).to_have_count(1)
        expect(line.locator("strong")).to_have_text(name)
        expect(line.locator("code")).to_have_text(
            "ID " + (str(team.ids[subject]) if owner else str(team.ids[subject])[:8])
        )
    expect(people.filter(has_text="Me Myself").locator("strong")).to_have_text("Me Myself (you)")
    # The person who was removed: their ID for an owner, nothing for anyone else, no name at all.
    expect(page.get_by_text("Former Member")).to_have_count(0)
    left = people.filter(has_text=str(team.ids["gone"])[:8])
    expect(left).to_have_count(1 if owner else 0)
    expect(page.locator("#workspace-people")).to_be_hidden() if owner else None
    if not owner:
        expect(page.get_by_role("list", name="Members", exact=True)).to_be_hidden()
        expect(page.locator("#access-panel select:visible")).to_have_count(0)
        return
    expect(left).to_contain_text("Member \u00b7 Inactive")
    # Controls say whom they act on, by ID first: a name could be made to read like another.
    second = str(team.ids["second"])
    line = people.filter(has_text=second)
    expect(line.get_by_role("combobox")).to_have_accessible_name(f"Role for ID {second}, Ana")
    for button in ("Save role", "Remove access"):
        expect(line.get_by_role("button", name=button)).to_have_accessible_name(
            f"{button} for ID {second}, Ana"
        )
    changes = rows(page, "Recent access changes")
    joined = changes.filter(has_text="Access granted").filter(has_text=code(second))
    expect(joined).to_contain_text(f"Ana {code(second)} \u00b7 Member \u00b7 Active")
    expect(joined).to_contain_text(f"Changed by Ana {code(team.ids['synthetic-owner'])}")
    removed = changes.filter(has_text="Membership changed")
    expect(removed).to_contain_text(code(team.ids["gone"]) + " \u00b7 Member \u00b7 Inactive")


def test_a_typed_name_cannot_pass_for_an_id_a_role_or_markup(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    team = Team(pg[0], provider)
    team.add("rtl", HEBREW)
    team.add("posing", "Owner \u00b7 Active")
    team.add("markup", "x")
    hostile = "<img src=x onerror=window.owned=1>\u202eevil"
    with pg[0].begin() as connection:
        # Past the server's own rule, as if that had failed.
        connection.execute(
            text("UPDATE users SET display_name=:name WHERE id=:id"),
            {"name": hostile, "id": team.ids["markup"]},
        )
    team.add(ME, None, Role.OWNER)
    lb.open_workspace(page, origin, provider)
    show_access(page)
    members = rows(page, "Members")
    expect(members).to_have_count(5)
    # Plain text only.
    expect(members.filter(has_text="onerror").locator("bdi")).to_have_text(hostile)
    expect(page.locator("#access-panel img")).to_have_count(0)
    assert page.evaluate("() => window.owned") is None
    # Whatever the direction of a name, the ID keeps its place after it and reads left to right.
    for listing in ("Members", "Recent access changes"):
        for subject in ("rtl", "markup", "posing"):
            line = rows(page, listing).filter(has_text=str(team.ids[subject])[:8]).first
            order = line.evaluate(
                """row => {
                    const box = e => e.getBoundingClientRect();
                    const name = row.querySelector("bdi"), id = row.querySelector("code");
                    return {
                        after: name.compareDocumentPosition(id) & 4,
                        right: box(id).left >= box(name).right || box(id).top >= box(name).bottom - 1,
                        inside: name.contains(id), isolate: getComputedStyle(name).unicodeBidi,
                        direction: getComputedStyle(id).direction,
                    };
                }"""
            )
            assert order["after"] and order["right"] and not order["inside"], (listing, subject)
            assert order["isolate"].startswith("isolate") and order["direction"] == "ltr"
    # A name that reads like a role stays in the name's place; the real role is beside it.
    posing = members.filter(has_text=str(team.ids["posing"]))
    expect(posing.locator("strong")).to_have_text("Owner \u00b7 Active")
    expect(posing.locator(".person-role")).to_have_text("Member \u00b7 Active")


def test_names_follow_invitation_joining_and_removal(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    workspace = lb.create_workspace_in_browser(page, origin, "Bake sale")
    service = MembershipService(pg[0])
    guest = Principal(provider, "guest")
    guest_id = service.register_profile(guest).id
    service.set_name(guest, NameChange(name="Bo Guest"))
    show_access(page)
    page.get_by_label("Registered user ID", exact=True).fill(str(guest_id))
    page.get_by_role("button", name="Send invitation", exact=True).click()
    pending = rows(page, "Pending invitations")
    expect(pending).to_contain_text(str(guest_id))
    expect(page.get_by_text("Bo Guest")).to_have_count(0)
    offer = service.invitations(guest)[0]
    service.decide_invitation(guest, offer.id, decision="accept", expected_version=offer.version)
    page.get_by_role("button", name="Refresh access details", exact=True).click()
    joined = rows(page, "Members").filter(has_text=str(guest_id))
    expect(joined.locator("strong")).to_have_text("Bo Guest")
    joined.get_by_role("button", name="Remove access").click()
    expect(joined).to_contain_text("Inactive")
    # Not even the owner still sees it, in the list or in the history.
    expect(page.get_by_text("Bo Guest")).to_have_count(0)
    expect(joined.locator("code")).to_have_text(f"ID {guest_id}")
    assert workspace


def test_names_go_when_you_leave_switch_or_sign_out(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    team = Team(pg[0], provider)
    team.name("synthetic-owner", "Ana")
    team.add(ME, "Cy", Role.OBSERVER)
    other = Team(pg[0], provider, "Zoo trip")
    other.add(ME)
    lb.open_workspace(page, origin, provider)
    show_access(page)
    ana = page.get_by_text("Ana", exact=True)
    selector = page.get_by_label("Workspace", exact=True)
    selector.select_option(str(team.id))
    expect(ana).to_have_count(1)

    # Removed while looking: the next answer takes the names away.
    team.service.change_member(
        team.owner,
        team.id,
        team.ids[ME],
        role=Role.OBSERVER,
        active=False,
        expected_version=1,
    )
    page.get_by_role("button", name="Refresh access details", exact=True).click()
    expect(page.get_by_text("Access details are unavailable.", exact=False)).to_be_visible()
    expect(ana).to_have_count(0)

    # A late answer for the workspace left behind is dropped.
    selector.select_option(str(other.id))
    expect(ana).to_have_count(1)
    late = [{"user_id": str(team.ids["synthetic-owner"]), "display_name": "Ana Late"}]
    everything = "() => document.querySelector('main').textContent"
    held = []
    page.route("**/people*", lambda route: held.append(route), times=1)
    with page.expect_request("**/people*"):
        page.get_by_role("button", name="Refresh access details", exact=True).click()
    selector.select_option(str(team.id))
    expect(page.locator("#access-people")).to_be_hidden()
    held[0].fulfill(json=late)
    page.wait_for_timeout(300)
    assert "Ana" not in page.evaluate(everything)
    expect(page.locator("#access-people")).to_be_hidden()

    # So is one that arrives after signing out.
    selector.select_option(str(other.id))
    expect(ana).to_have_count(1)
    page.route("**/people*", lambda route: held.append(route), times=1)
    with page.expect_request("**/people*"):
        page.get_by_role("button", name="Refresh access details", exact=True).click()
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.locator("#access-panel")).to_be_hidden()
    held[1].fulfill(json=late)
    page.wait_for_timeout(300)
    assert "Ana" not in page.evaluate(everything)
    assert page.evaluate("() => document.body.textContent.includes('Cy')") is False
    expect(page.locator("#display-name")).to_have_value("")


@pytest.mark.parametrize("answer", [404, 429, 503, "lost"])
def test_an_unsaved_name_says_so_and_can_be_tried_again(login_browser, answer):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Retry")
    page.route(
        "**/me/name",
        lambda route: route.abort() if answer == "lost" else route.fulfill(status=answer, json={}),
        times=1,
    )
    save_name(page, "Ana")
    feedback = page.locator("#name-feedback")
    expect(feedback).to_have_text("Could not confirm that your name was saved. Try again.")
    expect(name_box(page)).to_have_value("Ana")
    expect(page.locator("#signed-in-account")).to_have_text(f"Signed in as {ME}")
    page.get_by_role("button", name="Save name", exact=True).click()
    expect(feedback).to_have_text("Name saved.")
    # Typing survives a reload of the lists around it.
    name_box(page).fill("Ana B")
    page.get_by_role("button", name="Refresh workspaces", exact=True).click()
    lb.wait_for_workspace_list(page)
    expect(name_box(page)).to_have_value("Ana B")


def test_reading_only_offers_no_name_form(login_browser, pg):
    from playwright.sync_api import expect

    page, _, origin, provider, sign, _ = login_browser
    team = Team(pg[0], provider)
    team.add("reader", "Ria")
    page.goto(origin + "/api/v2/test-login-browser")
    token = sign("reader", scope="flowpilot:read")
    issued = lb.fetch(
        page,
        "/api/v2/session",
        method="POST",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert issued["status"] == 201, issued
    page.goto(origin + "/api/v2/workspace")
    lb.wait_for_workspace_list(page)
    lb.open_invitations(page)
    expect(page.locator("#invitation-user-id")).to_have_text(UUID)
    expect(page.locator("#name-form")).to_be_hidden()
    show_access(page)
    expect(page.locator("#access-name")).to_have_text("Ria")
    expect(page.get_by_role("button", name="Change name", exact=True)).to_be_hidden()


@pytest.mark.parametrize("width", [390, 768, 1440])
def test_long_and_tall_names_fit(login_browser, pg, width):
    from playwright.sync_api import expect

    page, _, origin, provider, _, _ = login_browser
    team = Team(pg[0], provider)
    longest = "W" * 100
    team.name("synthetic-owner", longest)
    team.add("tall", "Z" + "\u0301" * 8 + "oe")
    team.add("rtl", HEBREW)
    team.add(ME, longest, Role.OWNER)
    page.set_viewport_size({"width": width, "height": 900})
    lb.open_workspace(page, origin, provider)
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        lb.open_invitations(page)
        page.get_by_text("About your name", exact=True).click()
        expect(page.get_by_text("It can be any name you like.", exact=False)).to_be_visible()
        mobile.check(page, f"name form {scheme}", width)
        # Nothing sticks out of the panel, which is narrow in a tablet's rail.
        assert page.locator("#name-form").evaluate(
            """form => {
                const edge = form.parentElement.getBoundingClientRect().right + 1;
                return [...form.querySelectorAll("*")]
                    .every(e => e.getBoundingClientRect().right <= edge);
            }"""
        )
        page.get_by_text("About your name", exact=True).click()
        mobile.view(page, "Today")
        show_access(page)
        expect(rows(page, "Members")).to_have_count(4)
        mobile.check(page, f"names {scheme}", width)
        # Stacked accents are cut at the row, so they cover nothing above it.
        clipped = (
            rows(page, "Members")
            .locator("bdi")
            .evaluate_all(
                "names => names.every(n => getComputedStyle(n.parentElement).overflowY !== 'visible')"
            )
        )
        assert clipped
