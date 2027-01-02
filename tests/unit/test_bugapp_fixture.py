from __future__ import annotations

from fastapi.testclient import TestClient

from fixtures.bugapp import BUG_CATALOG, create_bugapp


def test_bugapp_catalog_has_ten_documented_bugs() -> None:
    assert len(BUG_CATALOG) == 10


def test_bugapp_seeded_bugs_vs_clean_mode() -> None:
    """Verify all 10 seeded bugs appear in buggy mode and resolve in --clean mode."""
    buggy = TestClient(create_bugapp(clean=False), follow_redirects=False)
    clean = TestClient(create_bugapp(clean=True), follow_redirects=False)

    # BUG-01: missing required validation on /register
    r1_bad = buggy.post("/register", data={"full_name": "", "email": "a@b.com", "bio": "ok"})
    r1_ok = clean.post("/register", data={"full_name": "", "email": "a@b.com", "bio": "ok"})
    assert r1_bad.status_code == 200 and 'role="alert"' not in r1_bad.text
    assert r1_ok.status_code == 400 and 'role="alert"' in r1_ok.text

    # BUG-02: no email-format validation
    r2_bad = buggy.post("/register", data={"full_name": "Alice", "email": "not-an-email", "bio": "ok"})
    r2_ok = clean.post("/register", data={"full_name": "Alice", "email": "not-an-email", "bio": "ok"})
    assert r2_bad.status_code == 200 and 'role="alert"' not in r2_bad.text
    assert r2_ok.status_code == 400 and "valid email" in r2_ok.text

    # BUG-03: reflected XSS in /search
    xss = "<script>alert(1)</script>"
    r3_bad = buggy.get("/search", params={"submitted": "1", "q": xss})
    r3_ok = clean.get("/search", params={"submitted": "1", "q": xss})
    assert xss in r3_bad.text
    assert xss not in r3_ok.text

    # BUG-04: HTTP 500 on apostrophe in /register
    r4_bad = buggy.post("/register", data={"full_name": "O'Brien", "email": "a@b.com", "bio": ""})
    r4_ok = clean.post("/register", data={"full_name": "O'Brien", "email": "a@b.com", "bio": ""})
    assert r4_bad.status_code == 500
    assert r4_ok.status_code == 200

    # BUG-05: broken redirect after login
    r5_bad = buggy.get("/login-redirect")
    r5_ok = clean.get("/login-redirect")
    assert r5_bad.headers["location"] == "/broken-dashboard-missing"
    assert buggy.get("/broken-dashboard-missing").status_code == 404
    assert r5_ok.headers["location"] == "/dashboard"
    assert clean.get("/dashboard").status_code == 200

    # BUG-06: wrong status code on /health-status
    assert buggy.get("/health-status").status_code == 500
    assert clean.get("/health-status").status_code == 200

    # BUG-07: negative quantity accepted
    r7_bad = buggy.post("/orders", data={"item_sku": "SKU-1", "quantity": "-5"})
    r7_ok = clean.post("/orders", data={"item_sku": "SKU-1", "quantity": "-5"})
    assert r7_bad.status_code == 200 and 'role="alert"' not in r7_bad.text
    assert r7_ok.status_code == 400 and 'role="alert"' in r7_ok.text

    # BUG-08: password echoed in URL (GET login form) vs POST redirect
    assert 'method="get"' in buggy.get("/login").text
    assert 'method="post"' in clean.get("/login").text

    # BUG-09: SQL text leaked in error message
    sqli = "' OR '1'='1"
    r9_bad = buggy.get("/search", params={"submitted": "1", "q": sqli})
    r9_ok = clean.get("/search", params={"submitted": "1", "q": sqli})
    assert "SQL syntax" in r9_bad.text
    assert "SQL syntax" not in r9_ok.text

    # BUG-10: no max length on bio
    r10_bad = buggy.post("/register", data={"full_name": "Alice", "email": "a@b.com", "bio": "A" * 120})
    r10_ok = clean.post("/register", data={"full_name": "Alice", "email": "a@b.com", "bio": "A" * 120})
    assert r10_bad.status_code == 200 and 'role="alert"' not in r10_bad.text
    assert r10_ok.status_code == 400 and "maximum length" in r10_ok.text.lower()
