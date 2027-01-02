from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import parse_qs

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SQLI_MARKERS = ("' or ", "'='", "union select", "--", "select *", "drop table")

BUG_CATALOG: list[dict[str, str]] = [
    {
        "id": "BUG-01",
        "name": "Missing required validation",
        "route": "/register",
        "description": "Empty or whitespace-only required fields on /register are accepted with no inline error.",
    },
    {
        "id": "BUG-02",
        "name": "No email-format validation",
        "route": "/register",
        "description": "Invalid email addresses are accepted on /register without inline validation feedback.",
    },
    {
        "id": "BUG-03",
        "name": "Reflected XSS in search",
        "route": "/search",
        "description": "Search query is rendered unescaped in HTML response.",
    },
    {
        "id": "BUG-04",
        "name": "HTTP 500 on an apostrophe",
        "route": "/register",
        "description": "Submitting an apostrophe in Full Name triggers an unhandled HTTP 500.",
    },
    {
        "id": "BUG-05",
        "name": "Broken redirect after login",
        "route": "/login-redirect",
        "description": "Post-login redirect target points to a missing route returning HTTP 404.",
    },
    {
        "id": "BUG-06",
        "name": "Wrong status code",
        "route": "/health-status",
        "description": "Healthy status page erroneously responds with HTTP 500 status code.",
    },
    {
        "id": "BUG-07",
        "name": "Negative quantity accepted",
        "route": "/orders",
        "description": "Orders endpoint accepts negative numeric quantities without inline validation.",
    },
    {
        "id": "BUG-08",
        "name": "Password echoed in the URL",
        "route": "/login",
        "description": "Login form submits credentials via GET, leaking password into query string URL.",
    },
    {
        "id": "BUG-09",
        "name": "SQL text leaked in an error message",
        "route": "/search",
        "description": "SQL-like input in search echoes raw database syntax and table name.",
    },
    {
        "id": "BUG-10",
        "name": "No max length",
        "route": "/register",
        "description": "Bio field accepts arbitrarily long strings (>50 chars) without validation.",
    },
]


async def _parse_urlencoded_form(request: Request) -> dict[str, str]:
    raw_body = (await request.body()).decode("utf-8", errors="replace")
    parsed = parse_qs(raw_body, keep_blank_values=True)
    return {k: (v[0] if v else "") for k, v in parsed.items()}


def create_bugapp(*, clean: bool = False) -> FastAPI:
    """Create the local FastAPI + Jinja2 seeded-bug benchmark application."""
    app = FastAPI(title="AutoTestAI BugApp", version="1.0.0")
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

    def _render(
        request: Request,
        template_name: str,
        *,
        status_code: int = 200,
        **context: object,
    ) -> HTMLResponse:
        ctx = {"clean": clean, **context}
        return templates.TemplateResponse(
            request=request,
            name=template_name,
            context=ctx,
            status_code=status_code,
        )

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return _render(
            request,
            "index.html",
            page_title="Home",
            heading="BugApp Storefront",
        )

    @app.get("/login", response_class=HTMLResponse)
    def login_get(
        request: Request,
        username: str = Query(default=""),
        password: str = Query(default=""),
        submitted: str = Query(default=""),
    ) -> HTMLResponse:
        errors: dict[str, str] = {}
        message = ""
        status_code = 200

        if submitted and clean:
            if not username.strip():
                errors["username"] = "Username is required."
            elif len(username) > 100:
                errors["username"] = "Username must be at most 100 characters."
            if not password.strip():
                errors["password"] = "Password is required."  # pragma: allowlist secret
            if errors:
                status_code = 400
            else:
                message = "Logged in via GET."
        elif submitted and not clean:
            # BUG-08: GET login leaves password echoed in URL query string
            message = f"Signed in as {username or 'guest'} (via GET query)."

        return _render(
            request,
            "login.html",
            status_code=status_code,
            page_title="Login",
            heading="Sign In",
            username=username,
            errors=errors,
            message=message,
        )

    @app.post("/login", response_model=None)
    async def login_post(request: Request) -> HTMLResponse | RedirectResponse:
        form = await _parse_urlencoded_form(request)
        username = form.get("username", "")
        password = form.get("password", "")
        errors: dict[str, str] = {}
        if not username.strip():
            errors["username"] = "Username is required."
        elif len(username) > 100:
            errors["username"] = "Username must be at most 100 characters."
        if not password.strip():
            errors["password"] = "Password is required."  # pragma: allowlist secret
        if errors:
            return _render(
                request,
                "login.html",
                status_code=400,
                page_title="Login",
                heading="Sign In",
                username=username,
                errors=errors,
                message="",
            )
        if clean:
            return RedirectResponse(url="/dashboard", status_code=303)
        return RedirectResponse(url="/broken-dashboard-missing", status_code=303)

    @app.get("/login-redirect", response_model=None)
    def login_redirect() -> RedirectResponse:
        if clean:
            return RedirectResponse(url="/dashboard", status_code=302)
        # BUG-05: broken redirect destination after login
        return RedirectResponse(url="/broken-dashboard-missing", status_code=302)

    @app.get("/broken-dashboard-missing", response_class=HTMLResponse)
    def broken_dashboard_missing(request: Request) -> HTMLResponse:
        return _render(
            request,
            "status.html",
            status_code=404,
            page_title="Missing Redirect Target",
            heading="404 Not Found",
            status_label="Broken redirect target reached after login.",
        )

    @app.get("/dashboard", response_class=HTMLResponse)
    def dashboard(request: Request) -> HTMLResponse:
        return _render(
            request,
            "dashboard.html",
            page_title="Dashboard",
            heading="Dashboard",
        )

    @app.get("/register", response_class=HTMLResponse)
    def register_get(request: Request) -> HTMLResponse:
        return _render(
            request,
            "register.html",
            page_title="Register",
            heading="Create Account",
            values={},
            errors={},
            message="",
        )

    @app.post("/register", response_class=HTMLResponse)
    async def register_post(request: Request) -> HTMLResponse:
        form = await _parse_urlencoded_form(request)
        full_name = form.get("full_name", "")
        email = form.get("email", "")
        bio = form.get("bio", "")
        if not clean:
            # BUG-04: HTTP 500 on apostrophe in Full Name
            if "'" in full_name:
                return HTMLResponse(
                    content="<h1>Internal Server Error</h1><p>Unhandled apostrophe exception.</p>",
                    status_code=500,
                )
            # BUG-01 (no required check), BUG-02 (no email check), BUG-10 (no max length check on bio)
            return _render(
                request,
                "register.html",
                page_title="Register",
                heading="Create Account",
                values={"full_name": full_name, "email": email, "bio": bio},
                errors={},
                message="Account registered successfully.",
            )

        errors: dict[str, str] = {}
        if not full_name.strip():
            errors["full_name"] = "Full Name is required."
        elif len(full_name) > 100:
            errors["full_name"] = "Full Name must be 100 characters or fewer."

        if not email.strip():
            errors["email"] = "Email is required."
        elif not _EMAIL_RE.match(email.strip()):
            errors["email"] = "Please enter a valid email address."

        if len(bio) > 50:
            errors["bio"] = "Bio exceeds maximum length of 50 characters."

        if errors:
            return _render(
                request,
                "register.html",
                status_code=400,
                page_title="Register",
                heading="Create Account",
                values={"full_name": full_name, "email": email, "bio": bio},
                errors=errors,
                message="",
            )
        return _render(
            request,
            "register.html",
            page_title="Register",
            heading="Create Account",
            values={"full_name": full_name, "email": email, "bio": bio},
            errors={},
            message="Account registered successfully.",
        )

    @app.get("/search", response_class=HTMLResponse)
    def search_get(
        request: Request,
        q: str = Query(default=""),
        submitted: str = Query(default=""),
    ) -> HTMLResponse:
        errors: dict[str, str] = {}
        result_html = ""
        result_text = ""
        status_code = 200

        if submitted:
            lower_q = q.lower()
            if not clean:
                if any(marker in lower_q for marker in _SQLI_MARKERS):
                    # BUG-09: Raw SQL syntax error text leaked in HTML response
                    result_text = (
                        "Database error: You have an error in your SQL syntax near "
                        f"'SELECT * FROM items WHERE title = {q}' (SQLSTATE 42000)"
                    )
                else:
                    # BUG-03: Unescaped raw HTML enables reflected XSS (and skips BUG-01/required check)
                    result_html = f"Showing results for: {q}"
            else:
                if not q.strip():
                    errors["q"] = "Search query is required."
                    status_code = 400
                else:
                    result_text = f"No catalog items matched query: {q}"

        return _render(
            request,
            "search.html",
            status_code=status_code,
            page_title="Search",
            heading="Catalog Search",
            q=q,
            errors=errors,
            result_html=result_html,
            result_text=result_text,
        )

    @app.get("/orders", response_class=HTMLResponse)
    def orders_get(request: Request) -> HTMLResponse:
        return _render(
            request,
            "orders.html",
            page_title="Orders",
            heading="Place Order",
            values={},
            errors={},
            message="",
        )

    @app.post("/orders", response_class=HTMLResponse)
    async def orders_post(request: Request) -> HTMLResponse:
        form = await _parse_urlencoded_form(request)
        item_sku = form.get("item_sku", "")
        quantity = form.get("quantity", "")
        if not clean:
            # BUG-07: accepts negative or invalid quantities silently
            return _render(
                request,
                "orders.html",
                page_title="Orders",
                heading="Place Order",
                values={"item_sku": item_sku, "quantity": quantity},
                errors={},
                message=f"Order submitted for {item_sku} x {quantity}.",
            )

        errors: dict[str, str] = {}
        if not item_sku.strip():
            errors["item_sku"] = "Item SKU is required."
        try:
            qty_val = int(quantity)
            if qty_val < 1:
                errors["quantity"] = "Quantity must be at least 1."
        except ValueError:
            errors["quantity"] = "Quantity must be a valid integer."

        if errors:
            return _render(
                request,
                "orders.html",
                status_code=400,
                page_title="Orders",
                heading="Place Order",
                values={"item_sku": item_sku, "quantity": quantity},
                errors=errors,
                message="",
            )
        return _render(
            request,
            "orders.html",
            page_title="Orders",
            heading="Place Order",
            values={"item_sku": item_sku, "quantity": quantity},
            errors={},
            message=f"Order confirmed for {item_sku} x {quantity}.",
        )

    @app.get("/health-status", response_class=HTMLResponse)
    def health_status(request: Request) -> HTMLResponse:
        # BUG-06: returns HTTP 500 despite healthy page copy
        code = 200 if clean else 500
        return _render(
            request,
            "status.html",
            status_code=code,
            page_title="System Status",
            heading="System Status",
            status_label="System Healthy",
        )

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the AutoTestAI BugApp server.")
    parser.add_argument("--clean", action="store_true", help="Run without seeded bugs.")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args(argv)
    uvicorn.run(
        create_bugapp(clean=bool(args.clean)),
        host=args.host,
        port=args.port,
        log_level="warning",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
