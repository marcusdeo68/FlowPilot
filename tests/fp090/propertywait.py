"""Put the pre-fix list wait (to_have_js_property) into a copy of test_login_browser.py."""

import re
import sys

path = sys.argv[1]
text = open(path, encoding="utf-8").read()
start = text.index("def wait_for_workspace_list(page):")
end = text.index("\n\n\n", start)
body = re.sub(r"    refresh = page\..*\n", '    refresh = page.locator("#refresh-workspaces")\n', text[start:end])
body, count = re.subn(
    r"expect\(refresh\)\.(to_be_attached|to_be_visible)\(",
    'expect(refresh).to_have_js_property("hidden", False, ',
    body,
)
assert count == 1, "the list wait was not found"
open(path, "w", encoding="utf-8").write(text[:start] + body + text[end:])
print(body)
