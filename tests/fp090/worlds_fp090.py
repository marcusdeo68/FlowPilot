"""Temporary FP-090 proof on a page with no FlowPilot code (removed before review)."""

import http.server
import os
import threading

import pytest

PAGE = b"""<!doctype html><title>t</title><span id="l">Save</span>
<button id="b" aria-labelledby="l">x</button><label for="i">Name</label><input id="i">"""
READ = "document.getElementById('b').ariaLabelledByElements.length"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


def main_then_isolated(page):
    page.evaluate(READ)
    page.get_by_label("Name").fill("x")


def isolated_then_main(page):
    page.get_by_label("Name").fill("x")
    page.evaluate(READ)


def one_world_many_reads(page):
    # Reads, garbage and reads again: what a page can do by itself.
    page.evaluate(
        f"""async () => {{ for (let n = 0; n < 300; n++) {{ {READ};
        let junk = []; for (let k = 0; k < 2000; k++) junk.push(new Array(100).fill(k));
        junk = null; if (n % 20 === 0) await new Promise(done => setTimeout(done, 5)); }} }}"""
    )


def isolated_only(page):
    for _ in range(100):
        page.get_by_label("Name").fill("x")


def property_wait_then_label(page):
    from playwright.sync_api import expect

    page.evaluate("setTimeout(() => { document.getElementById('i').hidden = false }, 300);"
                  "document.getElementById('i').hidden = true")
    expect(page.locator("#i")).to_have_js_property("hidden", False)
    page.get_by_label("Name").fill("x")


def attached_wait_then_label(page):
    from playwright.sync_api import expect

    page.evaluate("setTimeout(() => { document.getElementById('i').hidden = false }, 300);"
                  "document.getElementById('i').hidden = true")
    expect(page.locator("#i:not([hidden])")).to_be_attached()
    page.get_by_label("Name").fill("x")


def test_worlds():
    from playwright.sync_api import sync_playwright

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as playwright, open(os.environ["STRESS_LOG"], "a") as log:
        for name in ("firefox",):
            for case in (main_then_isolated, isolated_then_main, one_world_many_reads,
                         isolated_only, property_wait_then_label, attached_wait_then_label):
                crashed, other = 0, set()
                for _ in range(20):
                    browser = getattr(playwright, name).launch()
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
                    try:
                        case(page)
                    except Exception as error:
                        text = str(error).splitlines()[0]
                        crashed += "crash" in text.lower()
                        other |= set() if "crash" in text.lower() else {text[:100]}
                    version = browser.version
                    browser.close()
                log.write(f"{crashed}/20 crash | {name} {version} | {case.__name__} {other or ''}\n")
    server.shutdown()
