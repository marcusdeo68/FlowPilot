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

TEXT_PAIRS = [
    ("berry", "blush"),
    ("text", "blush"),
    ("accent", "blush"),
    ("text", "bg"),
    ("text", "surface"),
    ("muted", "surface"),
    ("muted", "bg"),
    ("muted", "note-bg"),
    ("muted", "popup-bg"),
    ("link", "surface"),
    ("link", "bg"),
    ("accent", "surface"),
    ("bg", "accent"),
    ("muted", "header-bg"),
    ("button-text", "button-bg"),
    ("text", "note-bg"),
    ("text", "popup-bg"),
    ("header-text", "header-bg"),
    ("text", "surface-alt"),
    ("muted", "surface-alt"),
    ("accent", "surface-alt"),
    ("accent", "popup-bg"),
    ("danger-text", "danger"),
    ("tone-info-text", "tone-info-bg"),
    ("tone-active-text", "tone-active-bg"),
    ("tone-warn-text", "tone-warn-bg"),
    ("tone-alert-text", "tone-alert-bg"),
    ("tone-done-text", "tone-done-bg"),
    ("tone-alert-text", "surface"),
    ("tone-alert-text", "surface-alt"),
    ("tone-warn-text", "surface"),
    ("tone-warn-text", "surface-alt"),
    ("link", "surface-alt"),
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
    """The workspace uses neutral surfaces and mint selection states."""
    light, _, _ = token_blocks()
    assert tokens(light["rose-mint"]) == {
        "text": "#202824",
        "bg": "#ffffff",
        "blush": "#f1f4f2",
        "berry": "#3a5548",
        "header-bg": "#f7f8f7",
        "header-text": "#202824",
        "header-border": "#627369",
        "header-focus": "#225746",
        "surface": "#ffffff",
        "surface-alt": "#f4f6f5",
        "section-border": "#e4e8e5",
        "divider": "#e4e8e5",
        "muted": "#626d66",
        "control-border": "#77837c",
        "button-bg": "#e5f2ea",
        "button-text": "#1e5742",
        "accent": "#287a5b",
        "link": "#226c50",
        "focus": "#206b50",
        "danger-text": "#fff",
        "danger": "#c0263a",
        "shadow": "#abb6af",
        "note-bg": "#f7f8f7",
        "note-border": "#e4e8e5",
        "popup-bg": "#f4f6f5",
        "view-today": "#196754",
        "view-work": "#287a5b",
        "view-inbox": "#49756b",
        "view-notes": "#756647",
        "view-access": "#49756b",
        "view-data": "#5f6b7d",
        "tone-info-text": "#235e56",
        "tone-info-bg": "#e1f1ec",
        "tone-active-text": "#175e4a",
        "tone-active-bg": "#d8f3e6",
        "tone-warn-text": "#8a4600",
        "tone-warn-bg": "#fff0d6",
        "tone-alert-text": "#a3182c",
        "tone-alert-bg": "#ffe3e6",
        "tone-done-text": "#166437",
        "tone-done-bg": "#dcf5e6",
    }


def test_dark_block_overrides_every_light_token():
    light, dark, _ = token_blocks()
    for palette in PALETTES:
        assert set(tokens(dark[palette])) == set(tokens(light[palette]))
    # The header focus ring stays white in both schemes.
    assert tokens(dark["rose-mint"])["header-focus"] == "#fff"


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
    # Resolve each semantic alias to its actual value before checking for literals.
    for alias in ("line", "elevation", "selected", "hover", "primary-ink"):
        declaration = re.search(rf"--{alias}:\s*([^;]+);", css)
        if declaration:
            css = css.replace(f"var(--{alias})", declaration[1])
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
    assert re.findall(r"url\((.*?)\)", stripped) == ['"/api/v2/inter-latin.woff2"']
    assert "@import" not in stripped
    # Non-color design tokens use --ds-, so --fp- stays the color namespace.
    values = re.findall(r"--fp-[a-z-]+\s*:\s*([^;]+);", stripped)
    assert values and all(value.strip().startswith("#") for value in values)
