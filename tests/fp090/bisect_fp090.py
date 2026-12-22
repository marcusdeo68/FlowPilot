"""Temporary FP-090 bisect: the reload path with CSS and step variants (removed before review)."""

import os
import re
import time
from pathlib import Path

import pytest
import test_login_browser as lb
from cssvariants import variants

pytestmark = [pytest.mark.browser, pytest.mark.postgres]
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
login_browser = lb.login_browser
WEB = Path("services/api/src/flowpilot_api/web/workspace.css")
TITLE = "Prepare the synthetic agenda"


def say(line):
    with open(os.environ["STRESS_LOG"], "a") as log:
        log.write(line + "\n")


def steps(page, plan):
    for step in plan.split():
        if step == "open":
            page.get_by_role("button", name="New task", exact=True).click()
        elif step == "fill":
            page.get_by_label("Task title", exact=True).fill(TITLE)
        elif step == "cancel":
            page.get_by_role("button", name="Cancel", exact=True).click()
        elif step == "reload":
            page.reload()
            lb.wait_for_workspace_list(page)
        elif step == "goto":
            page.goto(page.url)
            lb.wait_for_workspace_list(page)
        elif step == "wait":
            page.wait_for_timeout(1000)
            page.evaluate("getComputedStyle(document.body).color")


def attempt(engine, state, origin, css, plan, scheme="dark"):
    browser, served = engine.launch(), []
    try:
        context = browser.new_context(ignore_https_errors=True, storage_state=state)
        page = context.new_page()
        page.set_default_timeout(10000)
        page.emulate_media(color_scheme=scheme)
        if css is not None:

            def serve(route):
                served.append(route.request.url)
                route.fulfill(status=200, content_type="text/css", body=css)

            page.route("**/workspace.css*", serve)
        page.goto(origin + "/api/v2/workspace")
        lb.wait_for_workspace_list(page)
        page.get_by_role("button", name="New task", exact=True).wait_for()
        if css is not None and not served:
            return "OTHER:the variant was not served"
        steps(page, plan)
        return "ok"
    except Exception as error:
        text = str(error).splitlines()[0]
        return "CRASH" if "crash" in text.lower() else "OTHER:" + text[:120]
    finally:
        browser.close()


@pytest.mark.parametrize("login_browser_engine", ["firefox"])
def test_bisect(login_browser):
    page, context, origin, provider, _, _ = login_browser
    lb.open_workspace(page, origin, provider)
    lb.create_workspace_in_browser(page, origin, "Synthetic browser workspace")
    state, engine = context.storage_state(), context.browser.browser_type
    say(f"browser {context.browser.version}")
    group, tries = os.environ["BISECT_GROUP"], int(os.environ.get("BISECT_TRIES", "4"))
    normal = "open fill cancel reload open fill"
    jobs = []
    if group == "steps":
        for plan in (
            normal,
            "open fill",
            "reload open fill",
            "open cancel reload open fill",
            "open fill reload open fill",
            "open fill cancel goto open fill",
            "open fill cancel open fill",
            "open fill cancel reload open wait",
            "open fill cancel reload wait open wait",
            "reload reload open fill",
        ):
            for scheme in ("dark", "light"):
                jobs.append((f"[{plan}] {scheme}", None, plan, scheme))
    else:
        found = variants(WEB.read_text(encoding="utf-8"))
        part, of = (int(n) for n in os.environ.get("BISECT_PART", "0/1").split("/"))
        for index, (name, css) in enumerate(found.items()):
            control = not re.match(r"(only|drop)-", name)
            if control if group == "control" else name.startswith(group) and index % of == part:
                jobs.append((name, css, normal, "dark"))
    until = float(os.environ["STRESS_UNTIL"])
    for name, css, plan, scheme in jobs:
        if time.time() > until:
            say(f"SKIPPED {name}")
            continue
        results = [attempt(engine, state, origin, css, plan, scheme) for _ in range(tries)]
        say(f"{results.count('CRASH')}/{tries} crash, {results.count('ok')} ok | {name}"
            + "".join(f" | {r}" for r in sorted(set(results)) if r.startswith("OTHER")))
