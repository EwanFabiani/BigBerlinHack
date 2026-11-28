"""End-to-end smoke test for the B2B Company Brand API."""

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")


def req(
    method: str,
    path: str,
    body: dict | None = None,
    token: str | None = None,
) -> tuple[int, dict | list | None]:
    url = f"{BASE_URL}{path}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except Exception:
            parsed = {"raw": raw}
        return err.code, parsed


def wait_healthy() -> None:
    for _ in range(30):
        try:
            code, data = req("GET", "/health")
            if code == 200 and isinstance(data, dict) and data.get("status") == "ok":
                print("[OK] Health check:", data)
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError("API did not become healthy within 30s")


def main() -> None:
    wait_healthy()
    suffix = uuid.uuid4().hex[:8]

    # 1. Register Company A
    code, reg_a = req(
        "POST",
        "/api/v1/auth/register",
        {
            "username": f"acme-{suffix}",
            "email": f"admin-{suffix}@acme.com",
            "password": "StrongPassword123!",
        },
    )
    assert code == 201 and isinstance(reg_a, dict), f"Expected 201, got {code}: {reg_a}"
    assert "access_token" in reg_a and reg_a["token_type"] == "bearer"
    print("[OK] 1. Register Company A:", reg_a["company"]["username"])

    # Duplicate check -> 409
    code, dup = req(
        "POST",
        "/api/v1/auth/register",
        {
            "username": f"acme-{suffix}",
            "email": f"admin-{suffix}@acme.com",
            "password": "StrongPassword123!",
        },
    )
    assert code == 409, f"Expected 409, got {code}: {dup}"

    # 2. Login Company A
    code, login_a = req(
        "POST",
        "/api/v1/auth/login",
        {
            "email": f"admin-{suffix}@acme.com",
            "password": "StrongPassword123!",
        },
    )
    assert code == 200 and isinstance(login_a, dict) and login_a["expires_in"] == 86400
    jwt_a = login_a["access_token"]
    print("[OK] 2. Login Company A")

    # 3. GET /me
    code, me_a = req("GET", "/api/v1/auth/me", token=jwt_a)
    assert code == 200 and isinstance(me_a, dict) and me_a["username"] == f"acme-{suffix}"
    print("[OK] 3. GET /api/v1/auth/me")

    # 4. Brand 404 before upsert, then PUT + GET
    code, _ = req("GET", "/api/v1/admin/brand", token=jwt_a)
    assert code == 404, f"Expected 404 before brand set, got {code}"

    code, brand_a = req(
        "PUT",
        "/api/v1/admin/brand",
        {
            "name": "Acme Corporation",
            "font": "Inter",
            "primary_color": "#0F172A",
            "secondary_color": "#38BDF8",
            "story": "Founded in Berlin to simplify enterprise workflows.",
            "target_customers": "Mid-market and enterprise B2B SaaS teams.",
            "values": "Clarity, Craftsmanship, Customer Obsession",
        },
        token=jwt_a,
    )
    assert code == 200 and isinstance(brand_a, dict) and brand_a["name"] == "Acme Corporation"
    code, brand_get = req("GET", "/api/v1/admin/brand", token=jwt_a)
    assert (
        code == 200
        and isinstance(brand_get, dict)
        and brand_get["primary_color"] == "#0F172A"
        and brand_get["values"] == "Clarity, Craftsmanship, Customer Obsession"
    )
    code, brand_patch = req(
        "PATCH",
        "/api/v1/admin/brand",
        {"font": "DM Sans"},
        token=jwt_a,
    )
    assert (
        code == 200
        and isinstance(brand_patch, dict)
        and brand_patch["font"] == "DM Sans"
        and brand_patch["name"] == "Acme Corporation"
        and brand_patch["values"] == "Clarity, Craftsmanship, Customer Obsession"
    )
    code, brand_patch_back = req(
        "PATCH",
        "/api/v1/admin/brand",
        {"font": "Inter"},
        token=jwt_a,
    )
    assert code == 200 and isinstance(brand_patch_back, dict) and brand_patch_back["font"] == "Inter"
    print("[OK] 4. Admin Brand upsert, patch & get")

    # 5. Add 2 logos, list logos
    code, logo1 = req(
        "POST",
        "/api/v1/admin/logos",
        {
            "description": "Primary dark-mode horizontal wordmark (SVG)",
            "url": "https://cdn.acme.com/brand/logo-dark.svg",
        },
        token=jwt_a,
    )
    assert code == 201 and isinstance(logo1, dict)
    code, logo2 = req(
        "POST",
        "/api/v1/admin/logos",
        {
            "description": "Light icon mark (PNG)",
            "url": "https://cdn.acme.com/brand/icon-light.png",
        },
        token=jwt_a,
    )
    assert code == 201 and isinstance(logo2, dict)
    code, logos_list = req("GET", "/api/v1/admin/logos", token=jwt_a)
    assert code == 200 and isinstance(logos_list, list) and len(logos_list) == 2
    print("[OK] 5. Admin Logos create & list")

    # 6. Issue employee token & verify onboarding payload + /skills/BRAND.md
    code, emp_created = req(
        "POST",
        "/api/v1/admin/employees",
        {"name": "alice@acme.com"},
        token=jwt_a,
    )
    assert code == 201 and isinstance(emp_created, dict)
    emp_token = emp_created["employee_token"]
    emp_id = emp_created["id"]
    assert emp_token.startswith("brnd_emp_") and len(emp_created["token_prefix"]) == 13
    assert emp_token in emp_created["onboarding_prompt"]
    assert "/skills/BRAND.md" in emp_created["onboarding_prompt"]
    assert "/mcp" in emp_created["onboarding_prompt"]
    assert emp_created["onboarding_prompt"] in emp_created["onboarding_message"]
    with urllib.request.urlopen(f"{BASE_URL}/skills/BRAND.md", timeout=10) as resp:
        assert resp.status == 200
        brand_md = resp.read().decode("utf-8")
        assert "~/.claude.json" in brand_md and "~/.codex/config.toml" in brand_md
        assert "~/.gemini/settings.json" in brand_md and "brnd_emp_" not in brand_md
    print("[OK] 6. Issue Employee Token, onboarding prompt & /skills/BRAND.md:", emp_created["token_prefix"])

    # 7. Verify token isolation
    code, _ = req("GET", "/api/v1/admin/brand", token=emp_token)
    assert code == 401
    code, _ = req("GET", "/api/v1/employee/brand", token=jwt_a)
    assert code == 401
    print("[OK] 7. Token scheme isolation (401)")

    # 8. Employee endpoints: /brand, /logos, /logos?q=dark, /context
    code, emp_brand = req("GET", "/api/v1/employee/brand", token=emp_token)
    assert code == 200 and isinstance(emp_brand, dict) and emp_brand["secondary_color"] == "#38BDF8"

    code, emp_logos_all = req("GET", "/api/v1/employee/logos", token=emp_token)
    assert code == 200 and isinstance(emp_logos_all, list) and len(emp_logos_all) == 2

    code, emp_logos_dark = req("GET", "/api/v1/employee/logos?q=dark", token=emp_token)
    assert (
        code == 200
        and isinstance(emp_logos_dark, list)
        and len(emp_logos_dark) == 1
        and "dark-mode" in emp_logos_dark[0]["description"]
    )

    code, emp_ctx = req("GET", "/api/v1/employee/context", token=emp_token)
    assert (
        code == 200
        and isinstance(emp_ctx, dict)
        and emp_ctx["company_username"] == f"acme-{suffix}"
        and len(emp_ctx["logos"]) == 2
    )
    print("[OK] 8. Employee /brand, /logos, /logos?q=dark, and /context")

    # 9. Verify last_used_at populated on admin employee list
    code, emp_list = req("GET", "/api/v1/admin/employees", token=jwt_a)
    assert code == 200 and isinstance(emp_list, list) and len(emp_list) == 1
    assert emp_list[0]["last_used_at"] is not None and emp_list[0]["revoked_at"] is None
    assert "employee_token" not in emp_list[0]
    print("[OK] 9. Employee list & last_used_at:", emp_list[0]["last_used_at"])

    # 10. Brand change requests (employee submits -> manager lists, approves, rejects)
    code, bad_req = req(
        "POST",
        "/api/v1/employee/requests",
        {"label": "unknown_field", "new_value": "nope"},
        token=emp_token,
    )
    assert code == 422, f"Expected 422 for invalid label, got {code}: {bad_req}"

    code, req1 = req(
        "POST",
        "/api/v1/employee/requests",
        {"label": "target customers", "new_value": "Enterprise engineering & AI teams"},
        token=emp_token,
    )
    assert code == 201 and isinstance(req1, dict) and req1["label"] == "target_customers"

    code, req2 = req(
        "POST",
        "/api/v1/employee/requests",
        {"label": "values", "new_value": "Move fast only"},
        token=emp_token,
    )
    assert code == 201 and isinstance(req2, dict) and req2["label"] == "values"

    code, emp_reqs = req("GET", "/api/v1/employee/requests", token=emp_token)
    assert code == 200 and isinstance(emp_reqs, list) and len(emp_reqs) == 2

    code, admin_reqs = req("GET", "/api/v1/admin/requests", token=jwt_a)
    assert (
        code == 200
        and isinstance(admin_reqs, list)
        and len(admin_reqs) == 2
        and admin_reqs[0]["employee_name"] == "alice@acme.com"
    )
    print("[OK] 10. Employee submitted requests & Manager listed GET /admin/requests")

    # 11. Tenant isolation check with Company B
    code, reg_b = req(
        "POST",
        "/api/v1/auth/register",
        {
            "username": f"globex-{suffix}",
            "email": f"admin-{suffix}@globex.com",
            "password": "StrongPassword123!",
        },
    )
    assert code == 201 and isinstance(reg_b, dict)
    jwt_b = reg_b["access_token"]
    code, _ = req("DELETE", f"/api/v1/admin/logos/{logo1['id']}", token=jwt_b)
    assert code == 404
    code, _ = req("DELETE", f"/api/v1/admin/employees/{emp_id}", token=jwt_b)
    assert code == 404
    code, _ = req("POST", f"/api/v1/admin/requests/{req1['id']}/approve", token=jwt_b)
    assert code == 404
    code, _ = req("POST", f"/api/v1/admin/requests/{req2['id']}/reject", token=jwt_b)
    assert code == 404
    print("[OK] 11. Multi-tenant isolation")

    # 12. Manager approves req1 (updates brand & deletes req1) and rejects req2 (deletes req2)
    code, approved_brand = req("POST", f"/api/v1/admin/requests/{req1['id']}/approve", token=jwt_a)
    assert (
        code == 200
        and isinstance(approved_brand, dict)
        and approved_brand["target_customers"] == "Enterprise engineering & AI teams"
    )
    code, _ = req("POST", f"/api/v1/admin/requests/{req2['id']}/reject", token=jwt_a)
    assert code == 204
    code, admin_reqs_after = req("GET", "/api/v1/admin/requests", token=jwt_a)
    assert code == 200 and isinstance(admin_reqs_after, list) and len(admin_reqs_after) == 0
    code, brand_after_reject = req("GET", "/api/v1/admin/brand", token=jwt_a)
    assert (
        code == 200
        and isinstance(brand_after_reject, dict)
        and brand_after_reject["values"] == "Clarity, Craftsmanship, Customer Obsession"
    )
    print("[OK] 12. Manager approve & reject change requests")

    # 13. Delete logo2 & revoke employee token as Company A
    code, _ = req("DELETE", f"/api/v1/admin/logos/{logo2['id']}", token=jwt_a)
    assert code == 204
    code, logos_after = req("GET", "/api/v1/admin/logos", token=jwt_a)
    assert code == 200 and isinstance(logos_after, list) and len(logos_after) == 1

    code, _ = req("DELETE", f"/api/v1/admin/employees/{emp_id}", token=jwt_a)
    assert code == 204

    code, err_revoked = req("GET", "/api/v1/employee/context", token=emp_token)
    assert code == 401, f"Expected 401 after revocation, got {code}: {err_revoked}"
    print("[OK] 13. Logo delete & Employee token revocation (401)")
    print("ALL SMOKE TESTS PASSED!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("SMOKE TEST FAILED:", exc, file=sys.stderr)
        sys.exit(1)
