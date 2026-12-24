"""Serve the same-origin workspace shell and its fixed assets."""

import json
from html import escape
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse

from flowpilot_api.session_routes import BrowserAuth
from flowpilot_api.work import TASK_TRANSITIONS

WORKSPACE_URL = "/api/v2/workspace"
HELP_URL = "/api/v2/help"
ASSETS = Path(__file__).with_name("web")


def workspace_ui(
    browser: BrowserAuth, *, login_enabled: bool, provider_logout: str | None = None
) -> APIRouter:
    router = APIRouter()
    shell = (ASSETS / "workspace.html").read_text(encoding="utf-8")
    help_page = (ASSETS / "help.html").read_text(encoding="utf-8")
    transitions = escape(json.dumps(TASK_TRANSITIONS), quote=True)
    logout = (
        ""
        if provider_logout is None
        else f' data-provider-logout="{escape(provider_logout, quote=True)}"'
    )
    shell = shell.replace(
        "<body>",
        f'<body data-login-enabled="{str(login_enabled).lower()}" '
        f'data-task-transitions="{transitions}"{logout}>',
        1,
    )

    @router.get(WORKSPACE_URL, include_in_schema=False)
    def workspace(request: Request):
        browser.check_navigation(request)
        return HTMLResponse(
            shell,
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
                )
            },
        )

    # The friend guide as a static page: no script, no data, the same for everyone (0107a).
    @router.get(HELP_URL, include_in_schema=False)
    def help_page_route(request: Request):
        browser.check_navigation(request)
        return HTMLResponse(
            help_page,
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; style-src 'self'; font-src 'self'; base-uri 'none'; "
                    "frame-ancestors 'none'; form-action 'none'"
                )
            },
        )

    @router.get(WORKSPACE_URL + ".js", include_in_schema=False)
    def script():
        return FileResponse(ASSETS / "workspace.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-ai.js", include_in_schema=False)
    def ai_script():
        return FileResponse(ASSETS / "workspace-ai.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-inbox.js", include_in_schema=False)
    def inbox_script():
        return FileResponse(ASSETS / "workspace-inbox.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-notes.js", include_in_schema=False)
    def notes_script():
        return FileResponse(ASSETS / "workspace-notes.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-events.js", include_in_schema=False)
    def events_script():
        return FileResponse(ASSETS / "workspace-events.js", media_type="text/javascript")

    # The worker fetches nothing, so its own policy allows nothing (0103).
    @router.get(WORKSPACE_URL + "-sw.js", include_in_schema=False)
    def workspace_service_worker():
        return FileResponse(
            ASSETS / "workspace-sw.js",
            media_type="text/javascript",
            headers={"Content-Security-Policy": "default-src 'none'"},
        )

    @router.get(WORKSPACE_URL + "-reminders.js", include_in_schema=False)
    def reminders_script():
        return FileResponse(ASSETS / "workspace-reminders.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-place.js", include_in_schema=False)
    def place_script():
        return FileResponse(ASSETS / "workspace-place.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-access.js", include_in_schema=False)
    def access_script():
        return FileResponse(ASSETS / "workspace-access.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-invitations.js", include_in_schema=False)
    def invitations_script():
        return FileResponse(ASSETS / "workspace-invitations.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-data.js", include_in_schema=False)
    def data_script():
        return FileResponse(ASSETS / "workspace-data.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-quality.js", include_in_schema=False)
    def quality_script():
        return FileResponse(ASSETS / "workspace-quality.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-sharing.js", include_in_schema=False)
    def sharing_script():
        return FileResponse(ASSETS / "workspace-sharing.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-checklist.js", include_in_schema=False)
    def checklist_script():
        return FileResponse(ASSETS / "workspace-checklist.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-feedback.js", include_in_schema=False)
    def feedback_script():
        return FileResponse(ASSETS / "workspace-feedback.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-connections.js", include_in_schema=False)
    def connections_script():
        return FileResponse(ASSETS / "workspace-connections.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-reply.js", include_in_schema=False)
    def reply_script():
        return FileResponse(ASSETS / "workspace-reply.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + "-week.js", include_in_schema=False)
    def week_script():
        return FileResponse(ASSETS / "workspace-week.js", media_type="text/javascript")

    @router.get(WORKSPACE_URL + ".css", include_in_schema=False)
    def styles():
        return FileResponse(ASSETS / "workspace.css", media_type="text/css")

    # Archivo (google/fonts), cut to Latin, weights 400-750 and widths 75-112. See Archivo-OFL.txt.
    @router.get("/api/v2/archivo-latin.woff2", include_in_schema=False)
    def archivo_font():
        return FileResponse(ASSETS / "archivo-latin.woff2", media_type="font/woff2")

    @router.get("/api/v2/Archivo-OFL.txt", include_in_schema=False)
    def archivo_license():
        return FileResponse(ASSETS / "Archivo-OFL.txt", media_type="text/plain")

    return router
