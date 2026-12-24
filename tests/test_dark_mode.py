"""Workspace palette tokens and WCAG AA contrast in light and dark modes."""

import re
from pathlib import Path

import flowpilot_api
import pytest

WEB = Path(flowpilot_api.__file__).with_name("web")
CSS = (WEB / "workspace.css").read_text(encoding="utf-8")
HTML = (WEB / "workspace.html").read_text(encoding="utf-8")
DARK_MEDIA = "@media (prefers-color-scheme: dark)"
PALETTES = ("rose-mint", "coastal", "lavender", "sand")
TOKEN = re.compile(r"(--fp-[a-z-]+)\s*:\s*(#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6})\s*;")
ROOT_RULE = re.compile(r"(?m)^[ \t]*:root \{[^{}]*\}")
PALETTE_RULE = re.compile(r'(?m)^[ \t]*:root\[data-palette="([a-z-]+)"\] \{[^{}]*\}')
COLOR_LITERAL = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(|"
    r"\b(?:white|black|red|green|blue|gray|grey|silver|transparent|currentcolor)\b",
    re.IGNORECASE,
)

GROUNDS = ("bg", "surface", "surface-alt")
HOLDERS = ("late", "event", "ask", "done", "plain")
TONES = ("info", "active", "warn", "alert", "done")
TEXT_PAIRS = [
    # The board, the strips and sheets on it, and what a sheet quotes.
    *((ink, ground) for ink in ("text", "muted", "link", "accent") for ground in GROUNDS),
    *((f"tone-{tone}-text", ground) for tone in TONES for ground in GROUNDS),
    *((f"tone-{tone}-text", f"tone-{tone}-bg") for tone in TONES),
    # Group labels and empty lists sit straight on the bay, in ink.
    ("text", "bay"),
    ("header-text", "header-bg"),
    ("header-text", "header-raised"),
    ("header-muted", "header-bg"),
    ("header-alert", "header-bg"),
    ("header-alert", "header-raised"),
    ("header-muted", "header-raised"),
    ("key-text", "accent"),
    ("key-text", "key-edge"),
    ("button-text", "button-bg"),
    # The holders carry icons and one red button's label, so they meet the text minimum.
    *(("on-holder", holder) for holder in HOLDERS),
    ("on-due", "due"),
]
NON_TEXT_PAIRS = [
    *((mark, ground) for mark in ("focus", "control-border") for ground in (*GROUNDS, "bay")),
    ("header-focus", "header-bg"),
    ("header-focus", "header-raised"),
    ("mark", "header-bg"),
    # Yellow is left out: its icon, "Today" in words and the holder's shape carry it.
    *((holder, "surface") for holder in HOLDERS),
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


def token_blocks(css=CSS):
    """Return the light and dark token rules and CSS with their tokens removed."""
    dark_start = css.index(DARK_MEDIA)
    dark_end = matching_brace(css, css.index("{", dark_start)) + 1
    schemes = []
    rest = []
    for source in (css[:dark_start], css[dark_start:dark_end]):
        root = ROOT_RULE.search(source)
        assert root, "Expected a default palette rule in each color scheme"
        overrides = list(PALETTE_RULE.finditer(source, root.end()))
        assert sorted(rule[1] for rule in overrides) == sorted(PALETTES[1:])
        schemes.append({PALETTES[0]: root[0], **{rule[1]: rule[0] for rule in overrides}})

        # Exempt only the hex token declarations in these rules from the color check.
        end = 0
        for rule in (root, *overrides):
            rest.extend((source[end : rule.start()], TOKEN.sub("", rule[0])))
            end = rule.end()
        rest.append(source[end:])
    return *schemes, "".join(rest) + css[dark_end:]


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


def palette_tokens(scheme, palette):
    light, dark, _ = token_blocks()
    blocks = light if scheme == "light" else dark
    default_tokens = tokens(blocks[PALETTES[0]])
    override = tokens(blocks[palette])
    assert override.keys() <= default_tokens.keys()
    return default_tokens | override


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("palette", PALETTES)
def test_text_pairs_meet_wcag_aa(scheme, palette):
    assert_contrast(palette_tokens(scheme, palette), TEXT_PAIRS, 4.5, f"{palette} {scheme}")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("palette", PALETTES)
def test_focus_and_control_borders_meet_non_text_contrast(scheme, palette):
    assert_contrast(palette_tokens(scheme, palette), NON_TEXT_PAIRS, 3, f"{palette} {scheme}")


def test_contrast_helper_rejects_a_known_low_contrast_pair():
    assert round(contrast("#000", "#fff"), 2) == 21
    with pytest.raises(AssertionError, match="muted on bg"):
        assert_contrast({"muted": "#777777", "bg": "#888888"}, [("muted", "bg")], 4.5, "bad")


def test_light_tokens_keep_the_design_palette():
    """The strip board: a mint board, white strips and a dark rail."""
    light, _, _ = token_blocks()
    assert tokens(light["rose-mint"]) == {
        "text": "#0f2620",
        "muted": "#40574e",
        "bg": "#b8d5c8",
        "bay": "#93b8a9",
        "bay-edge": "#789f90",
        "surface": "#ffffff",
        "surface-alt": "#edf4f0",
        "divider": "#c5d6ce",
        "edge": "#5d7f71",
        "control-border": "#40574e",
        "header-bg": "#12382e",
        "header-raised": "#1d4a3e",
        "header-text": "#e4f1eb",
        "header-muted": "#a9c8bb",
        "header-alert": "#ffb4ad",
        "header-focus": "#fff",
        "mark": "#f58a45",
        "accent": "#12382e",
        "key-text": "#ffffff",
        "key-edge": "#04130e",
        "button-bg": "#0f2620",
        "button-text": "#ffffff",
        "link": "#12382e",
        "focus": "#0b3fa8",
        "shadow": "#04130e",
        "late": "#bf2a2e",
        "due": "#f2b81f",
        "event": "#1d5e9e",
        "ask": "#c84a08",
        "done": "#1f7748",
        "plain": "#5b7a6d",
        "on-holder": "#ffffff",
        "on-due": "#2b2000",
        "tone-info-text": "#174c82",
        "tone-info-bg": "#dbe9f7",
        "tone-active-text": "#14553a",
        "tone-active-bg": "#d5ebdf",
        "tone-warn-text": "#6b4a00",
        "tone-warn-bg": "#fbe8b2",
        "tone-alert-text": "#a81f24",
        "tone-alert-bg": "#fbdedd",
        "tone-done-text": "#17603a",
        "tone-done-bg": "#d3ecdc",
    }


def test_dark_block_overrides_every_light_token():
    light, dark, _ = token_blocks()
    for palette in PALETTES:
        assert set(tokens(dark[palette])) == set(tokens(light[palette]))
    # The rail is dark in both schemes, so its focus ring stays white in both.
    for scheme in (light, dark):
        assert tokens(scheme["rose-mint"])["header-focus"] == "#fff"


COLOR_PROPERTY = re.compile(
    r"(?:color|background(?:-color)?|border(?:-(?:top|right|bottom|left))?(?:-color)?|"
    r"outline(?:-color)?|box-shadow|text-decoration(?:-color)?|caret-color|"
    r"accent-color|column-rule(?:-color)?|fill|stroke)",
    re.IGNORECASE,
)
NON_COLOR_WORDS = {
    "inset",
    "none",
    "solid",
    "dashed",
    "dotted",
    "double",
    "inherit",
    "initial",
    "unset",
}


def color_literals(css: str) -> list[str]:
    """Declarations that set a color by anything other than a --fp- token.

    Any property: hex, color functions, or common keywords. Color-bearing
    properties: any identifier left after removing var(), lengths, and
    style keywords, so named colors such as rebeccapurple are caught too.
    """
    # Resolve the one semantic alias to its actual value before checking for literals.
    declaration = re.search(r"--line:\s*([^;]+);", css)
    if declaration:
        css = css.replace("var(--line)", declaration[1])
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
    light, _, rest = token_blocks()
    literals = color_literals(rest)
    assert not literals, literals
    used = set(re.findall(r"var\(--fp-([a-z-]+)\)", rest))
    assert used == set(tokens(light["rose-mint"])), "Every token should be used"


def test_color_literal_check_covers_regular_rules_inside_dark_media():
    sample = CSS.replace(f"{DARK_MEDIA} {{", f"{DARK_MEDIA} {{ p {{ color: red; }}", 1)
    _, _, rest = token_blocks(sample)
    assert color_literals(rest) == ["color: red"]


def test_color_scheme_is_declared_in_css_and_html():
    light, _, _ = token_blocks()
    assert "color-scheme: light dark;" in light["rose-mint"]
    meta = '<meta name="color-scheme" content="light dark">'
    assert meta in HTML
    assert HTML.index(meta) < HTML.index('<link rel="stylesheet" href="/api/v2/workspace.css">')


def test_motion_policy_and_no_external_assets():
    """Keep transitions short and non-geometric and load only the bundled font."""
    stripped = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert "@media (prefers-reduced-motion: reduce)" in stripped
    for value in re.findall(r"transition\s*:\s*([^;]+);", stripped):
        if "none" in value:
            continue
        properties = {part.split()[0] for part in value.split(",")}
        assert properties <= {"box-shadow", "opacity", "background-color", "border-color"}, value
        assert all("var(--ds-ease)" in part for part in value.split(","))
    assert "--ds-ease: 150ms ease-out;" in stripped
    assert re.findall(r"url\((.*?)\)", stripped) == ['"/api/v2/archivo-latin.woff2"']
    assert "@import" not in stripped
    # Non-color design tokens use --ds-, so --fp- stays the color namespace.
    values = re.findall(r"--fp-[a-z-]+\s*:\s*([^;]+);", stripped)
    assert values and all(value.strip().startswith("#") for value in values)
