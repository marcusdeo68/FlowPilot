"""Dark mode color tokens and WCAG AA contrast for both schemes (0072)."""

import re
from pathlib import Path

import flowpilot_api
import pytest

WEB = Path(flowpilot_api.__file__).with_name("web")
CSS = (WEB / "workspace.css").read_text(encoding="utf-8")
HTML = (WEB / "workspace.html").read_text(encoding="utf-8")
DARK_MEDIA = "@media (prefers-color-scheme: dark)"
TOKEN = re.compile(r"(--fp-[a-z-]+)\s*:\s*(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6})\s*;")
COLOR_LITERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(|"
    r"\b(?:white|black|red|green|blue|gray|grey|silver|transparent|currentcolor)\b",
    re.IGNORECASE,
)

TEXT_PAIRS = [
    ("text", "bg"),
    ("text", "surface"),
    ("muted", "surface"),
    ("muted", "bg"),
    ("muted", "note-bg"),
    ("muted", "popup-bg"),
    ("link", "surface"),
    ("link", "bg"),
    ("accent", "surface"),
    ("button-text", "button-bg"),
    ("text", "note-bg"),
    ("text", "popup-bg"),
    ("header-text", "header-bg"),
]
NON_TEXT_PAIRS = [
    ("focus", "bg"),
    ("focus", "surface"),
    ("focus", "note-bg"),
    ("focus", "popup-bg"),
    ("control-border", "surface"),
    ("control-border", "bg"),
    ("control-border", "popup-bg"),
    ("header-focus", "header-bg"),
    ("header-border", "header-bg"),
]


def matching_brace(text, open_index):
    depth = 0
    for index in range(open_index, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise AssertionError("Unbalanced braces in workspace.css")


def token_blocks():
    """Return (light block, dark block, CSS with both blocks removed)."""
    dark_start = CSS.index(DARK_MEDIA)
    dark_end = matching_brace(CSS, CSS.index("{", dark_start))
    dark = CSS[dark_start : dark_end + 1]
    light_start = CSS.index(":root {")
    assert light_start < dark_start, "Light tokens must come before the dark override"
    light_end = matching_brace(CSS, CSS.index("{", light_start))
    light = CSS[light_start : light_end + 1]
    assert "--fp-" in light and light_end < dark_start
    rest = CSS[:light_start] + CSS[light_end + 1 : dark_start] + CSS[dark_end + 1 :]
    return light, dark, rest


def tokens(block):
    found = dict(TOKEN.findall(block))
    assert found, "No --fp- color tokens found"
    return {name.removeprefix("--fp-"): value for name, value in found.items()}


def luminance(color):
    value = color.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def assert_contrast(palette, pairs, minimum, scheme):
    failures = [
        f"{fg} on {bg}: {contrast(palette[fg], palette[bg]):.2f}"
        for fg, bg in pairs
        if contrast(palette[fg], palette[bg]) < minimum
    ]
    assert not failures, f"{scheme} below {minimum}:1: {failures}"


def schemes():
    light, dark, _ = token_blocks()
    light_tokens = tokens(light)
    return {"light": light_tokens, "dark": {**light_tokens, **tokens(dark)}}


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_text_pairs_meet_wcag_aa(scheme):
    assert_contrast(schemes()[scheme], TEXT_PAIRS, 4.5, scheme)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_focus_and_control_borders_meet_non_text_contrast(scheme):
    assert_contrast(schemes()[scheme], NON_TEXT_PAIRS, 3, scheme)


def test_contrast_helper_rejects_a_known_low_contrast_pair():
    assert round(contrast("#000", "#fff"), 2) == 21
    with pytest.raises(AssertionError, match="muted on bg"):
        assert_contrast({"muted": "#777777", "bg": "#888888"}, [("muted", "bg")], 4.5, "bad")


def test_light_tokens_keep_the_existing_palette():
    light, _, _ = token_blocks()
    assert tokens(light) == {
        "text": "#152924",
        "bg": "#f3f6f4",
        "header-bg": "#193a31",
        "header-text": "#fff",
        "header-border": "#bcd3c8",
        "header-focus": "#fff",
        "surface": "#fff",
        "section-border": "#cddbd4",
        "divider": "#d8e2dd",
        "muted": "#456359",
        "control-border": "#60796d",
        "button-bg": "#275745",
        "button-text": "#fff",
        "accent": "#275745",
        "link": "#1c5840",
        "focus": "#007b60",
        "note-bg": "#fff8d8",
        "note-border": "#d8c886",
        "popup-bg": "#eaf4ef",
    }


def test_dark_block_overrides_every_light_token():
    light, dark, _ = token_blocks()
    assert set(tokens(dark)) == set(tokens(light))
    assert ":root" in dark
    # The header focus ring stays white in both schemes.
    assert tokens(dark)["header-focus"] == "#fff"


def test_no_color_literal_outside_the_token_blocks():
    _, _, rest = token_blocks()
    declarations = [
        value
        for body in re.findall(r"\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", rest, flags=re.S))
        for value in re.findall(r":\s*([^;]+)", body)
    ]
    literals = [value for value in declarations if COLOR_LITERAL.search(value)]
    assert not literals, literals
    used = set(re.findall(r"var\(--fp-([a-z-]+)\)", rest))
    assert used == set(tokens(token_blocks()[0])), "Every token should be used"


def test_color_scheme_is_declared_in_css_and_html():
    light, _, _ = token_blocks()
    assert "color-scheme: light dark;" in light
    meta = '<meta name="color-scheme" content="light dark">'
    assert meta in HTML
    assert HTML.index(meta) < HTML.index('<link rel="stylesheet" href="/api/v2/workspace.css">')
