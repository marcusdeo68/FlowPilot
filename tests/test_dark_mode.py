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
    ("text", "surface-alt"),
    ("muted", "surface-alt"),
    ("accent", "surface-alt"),
    ("accent", "popup-bg"),
    ("button-text", "danger"),
    ("tone-info-text", "tone-info-bg"),
    ("tone-active-text", "tone-active-bg"),
    ("tone-warn-text", "tone-warn-bg"),
    ("tone-alert-text", "tone-alert-bg"),
    ("tone-done-text", "tone-done-bg"),
    ("tone-alert-text", "surface"),
    ("muted", "surface-alt"),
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
    ("focus", "surface-alt"),
    ("control-border", "surface-alt"),
    ("tone-alert-text", "surface"),
    ("tone-info-text", "surface"),
    ("view-data", "surface"),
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


def test_light_tokens_keep_the_design_palette():
    """0109a replaced the 0072 green palette with the Flight Deck palette on purpose."""
    light, _, _ = token_blocks()
    assert tokens(light) == {
        "text": "#1d1a33",
        "bg": "#f6f5fb",
        "header-bg": "#231a4f",
        "header-text": "#fff",
        "header-border": "#c9c2f0",
        "header-focus": "#fff",
        "surface": "#fff",
        "surface-alt": "#f0eefa",
        "section-border": "#e2def2",
        "divider": "#e9e6f3",
        "muted": "#57536e",
        "control-border": "#7a7594",
        "button-bg": "#5b3fd9",
        "button-text": "#fff",
        "accent": "#5b3fd9",
        "link": "#4b32c8",
        "focus": "#6c4cf0",
        "danger": "#c0263a",
        "shadow": "#d9d5ea",
        "note-bg": "#fff4c7",
        "note-border": "#e8cf6a",
        "popup-bg": "#efeafe",
        "view-today": "#e8622e",
        "view-work": "#5b3fd9",
        "view-inbox": "#d63a75",
        "view-notes": "#d99a00",
        "view-access": "#2f6fde",
        "view-data": "#5f6b7d",
        "tone-info-text": "#1c4fa6",
        "tone-info-bg": "#e3edff",
        "tone-active-text": "#4a2fc0",
        "tone-active-bg": "#ebe5ff",
        "tone-warn-text": "#8a4600",
        "tone-warn-bg": "#fff0d6",
        "tone-alert-text": "#a3182c",
        "tone-alert-bg": "#ffe3e6",
        "tone-done-text": "#166437",
        "tone-done-bg": "#dcf5e6",
    }


def test_dark_block_overrides_every_light_token():
    light, dark, _ = token_blocks()
    assert set(tokens(dark)) == set(tokens(light))
    assert ":root" in dark
    # The header focus ring stays white in both schemes.
    assert tokens(dark)["header-focus"] == "#fff"


COLOR_PROPERTY = re.compile(
    r"(?:color|background(?:-color)?|border(?:-(?:top|right|bottom|left))?(?:-color)?|"
    r"outline(?:-color)?|box-shadow|text-decoration(?:-color)?|caret-color|"
    r"accent-color|column-rule(?:-color)?|fill|stroke)",
    re.IGNORECASE,
)
NON_COLOR_WORDS = {"none", "solid", "dashed", "dotted", "double", "inherit", "initial", "unset"}


def color_literals(css: str) -> list[str]:
    """Declarations that set a color by anything other than a --fp- token.

    Any property: hex, color functions, or common keywords. Color-bearing
    properties: any identifier left after removing var(), lengths, and
    style keywords, so named colors such as rebeccapurple are caught too.
    """
    found = []
    stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for body in re.findall(r"\{([^{}]*)\}", stripped):
        for prop, value in re.findall(r"([a-zA-Z-]+)\s*:\s*([^;]+)", body):
            if COLOR_LITERAL.search(value):
                found.append(f"{prop}: {value.strip()}")
                continue
            if not COLOR_PROPERTY.fullmatch(prop.strip()):
                continue
            rest = re.sub(r"var\(--fp-[a-z-]+\)", "", value)
            rest = re.sub(r"-?\d*\.?\d+[a-z%]*", "", rest, flags=re.I)
            words = {w.lower() for w in re.findall(r"[a-zA-Z-]+", rest)} - NON_COLOR_WORDS
            if words:
                found.append(f"{prop}: {value.strip()}")
    return found


def test_color_literal_check_catches_named_colors():
    sample = "section { background-color: rebeccapurple; border: 1px solid var(--fp-divider); }"
    assert color_literals(sample) == ["background-color: rebeccapurple"]
    assert color_literals("a { color: var(--fp-link); outline: 2px solid var(--fp-focus); }") == []
    assert color_literals("li { border-top: 1px solid #abc; }") == ["border-top: 1px solid #abc"]


def test_no_color_literal_outside_the_token_blocks():
    _, _, rest = token_blocks()
    literals = color_literals(rest)
    assert not literals, literals
    used = set(re.findall(r"var\(--fp-([a-z-]+)\)", rest))
    assert used == set(tokens(token_blocks()[0])), "Every token should be used"


def test_color_scheme_is_declared_in_css_and_html():
    light, _, _ = token_blocks()
    assert "color-scheme: light dark;" in light
    meta = '<meta name="color-scheme" content="light dark">'
    assert meta in HTML
    assert HTML.index(meta) < HTML.index('<link rel="stylesheet" href="/api/v2/workspace.css">')


def test_motion_policy_and_no_external_assets():
    """0109a: only box-shadow and opacity animate, reduced motion stops them, nothing is fetched."""
    stripped = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert "@media (prefers-reduced-motion: reduce)" in stripped
    for value in re.findall(r"transition\s*:\s*([^;]+);", stripped):
        if "none" in value:
            continue
        properties = {part.split()[0] for part in value.split(",")}
        assert properties <= {"box-shadow", "opacity"}, value
    assert "url(" not in stripped and "@import" not in stripped
    # Non-color design tokens use --ds-, so --fp- stays the color namespace.
    values = re.findall(r"--fp-[a-z-]+\s*:\s*([^;]+);", stripped)
    assert values and all(value.strip().startswith("#") for value in values)
