"""Temporary FP-090 stress: repeat the crashing step in Firefox (removed before review)."""

import os
import time

import pytest
import test_login_browser as lb

pytestmark = [pytest.mark.browser, pytest.mark.postgres]
login_browser_headless = lb.login_browser_headless
login_browser_provider_logout = lb.login_browser_provider_logout
login_browser_context = lb.login_browser_context
login_browser = lb.login_browser

UNTIL = float(os.environ.get("STRESS_UNTIL", "0"))
MODE = os.environ.get("STRESS_MODE", "fresh")
CYCLES = int(os.environ.get("STRESS_CYCLES", "40"))


@pytest.fixture(autouse=True)
def before_deadline(no_model_credentials):
    if time.time() > UNTIL:
        pytest.skip("time budget used")


def note(line):
    with open(os.environ["STRESS_LOG"], "a") as log:
        log.write(line + "\n")


def open_and_fill(page, title):
    page.get_by_role("button", name="New task", exact=True).click()
    page.get_by_label("Task title", exact=True).fill(title)


@pytest.mark.parametrize("login_browser_engine", ["firefox"])
@pytest.mark.parametrize("attempt", range(1000))
def test_stress(login_browser, attempt):
    page, _, origin, provider, _, _ = login_browser
    scheme = "dark" if MODE != "loop" or attempt % 2 == 0 else "light"
    where = {"step": "sign-in", "done": 0}
    try:
        page.emulate_media(color_scheme=scheme)
        lb.open_workspace(page, origin, provider)
        where["step"] = "create workspace"
        lb.create_workspace_in_browser(page, origin, "Synthetic browser workspace")
        where["step"] = "first open and fill"
        open_and_fill(page, "Prepare the synthetic agenda")
        where["done"] = 1
        if MODE == "loop":
            for cycle in range(CYCLES):
                where["step"] = f"cycle {cycle}"
                page.get_by_role("button", name="Cancel", exact=True).click()
                if cycle % 10 == 9:
                    page.reload()
                    lb.wait_for_workspace_list(page)
                open_and_fill(page, f"Synthetic task {cycle}")
                where["done"] += 1
        else:
            where["step"] = "create task"
            page.get_by_role("button", name="Create task", exact=True).click()
            page.get_by_text("Prepare the synthetic agenda", exact=True).wait_for()
        note(f"ok scheme={scheme} opens={where['done']}")
    except Exception as error:
        text = str(error).splitlines()[0]
        kind = "CRASH" if "crash" in text.lower() else "OTHER"
        note(f"{kind} scheme={scheme} opens={where['done']} step={where['step']} error={text}")
        raise
