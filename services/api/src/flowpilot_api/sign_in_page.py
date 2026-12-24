"""The fixed pages around sign-in and connecting an account (0139).

They hold no script and load nothing. The one inline style below is allowed by its
hash, so the style and the policy that admits it are built here, together.
"""

import base64
import hashlib
from pathlib import Path

from fastapi.responses import HTMLResponse

# read_text turns a Windows checkout's CRLF into LF, which is what a browser hashes.
STYLE = Path(__file__).with_name("web").joinpath("sign-in.css").read_text(encoding="ascii")
STYLE_HASH = base64.b64encode(hashlib.sha256(STYLE.encode("ascii")).digest()).decode("ascii")
ABOUT = (
    "FlowPilot is a small, invite-only pilot that keeps your tasks, events and notes in one place."
)
BRAND = (
    "<header><svg width=28 height=28 viewBox='0 0 28 28' aria-hidden=true>"
    "<path d='M2 4h19v5.5H2zM2 18.5h19V24H2z'/><path d='M8 11.25h19v5.5H8z'/></svg>"
    "FlowPilot</header>"
)


def fixed_page(
    title: str,
    content: str,
    status: int = 200,
    *,
    form_action: str = "'self'",
    styled: bool = True,
) -> HTMLResponse:
    """``title`` and ``content`` are trusted HTML; callers escape anything from a request."""
    style = f"<style>{STYLE}</style>" if styled else ""
    style_policy = f"; style-src 'sha256-{STYLE_HASH}'" if styled else ""
    return HTMLResponse(
        "<!doctype html><html lang=en><meta charset=utf-8>"
        '<meta name=viewport content="width=device-width, initial-scale=1">'
        f"<title>{title}</title>{style}{BRAND if styled else ''}<main>{content}</main></html>",
        status_code=status,
        headers={
            "Content-Security-Policy": f"default-src 'none'; form-action {form_action};"
            f" base-uri 'none'; frame-ancestors 'none'{style_policy}",
            "Cache-Control": "no-store",
            # Keep callback query strings and one-time codes private while allowing
            # Chromium to supply the actual Origin on same-origin form submissions.
            "Referrer-Policy": "strict-origin",
        },
    )
