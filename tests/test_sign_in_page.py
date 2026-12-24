"""The fixed style of the sign-in and connection pages, without a browser (0139)."""

import re

import pytest
from flowpilot_api.sign_in_page import ABOUT, STYLE
from test_dark_mode import CSS, HTML, assert_contrast, color_literals, token_blocks, tokens

BLOCK = re.compile(
    r":root \{(?:\s*color-scheme: light dark;)?((?:\s*--fp-[a-z-]+: #[0-9a-f]{6};)+)"
)


def palettes():
    light, dark = (dict(re.findall(r"--fp-([a-z-]+): ([^;]+);", b)) for b in BLOCK.findall(STYLE))
    return {"light": light, "dark": dark}


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_colors_equal_the_workspace_default_palette(scheme):
    workspace = tokens(token_blocks(CSS)[scheme == "dark"]["rose-mint"])
    own = palettes()[scheme]
    assert own == {name: workspace[name] for name in own}


def test_every_color_is_a_used_token_in_both_schemes():
    light, dark = palettes().values()
    assert light.keys() == dark.keys()
    rest = BLOCK.sub(":root {", STYLE)
    assert not color_literals(rest), color_literals(rest)
    assert set(re.findall(r"var\(--fp-([a-z-]+)\)", rest)) == set(light)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_colors_meet_wcag_aa(scheme):
    palette = palettes()[scheme]
    text = [("text", "surface"), ("key-text", "accent"), ("link", "surface")]
    assert_contrast(palette, [*text, ("header-text", "header-bg")], 4.5, scheme)
    marks = [("focus", "surface"), ("accent", "surface"), ("mark", "header-bg")]
    assert_contrast(palette, marks, 3, scheme)


def test_style_loads_nothing_and_cannot_leave_its_element():
    # The page's policy allows this exact text only; it must not ask for anything else.
    assert not re.search(r"url\(|@import|@font-face|image\(|expression|<|\\", STYLE, re.I)


def test_the_workspace_says_the_same_sentence_when_signed_out():
    assert f'<p id="about-flowpilot" hidden>{ABOUT}</p>' in HTML
