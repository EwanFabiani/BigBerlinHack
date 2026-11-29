"""End-to-end smoke test for the B2B Company Brand API (flexible BrandProfile + BrandBlock + BrandAsset)."""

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

    # 2. Login Company A
    code, login_a = req(
        "POST",
        "/api/v1/auth/login",
        {"email": f"admin-{suffix}@acme.com", "password": "StrongPassword123!"},
    )
    assert code == 200 and isinstance(login_a, dict) and login_a["expires_in"] == 86400
    jwt_a = login_a["access_token"]
    print("[OK] 2. Login Company A")

    # 3. GET /me
    code, me_a = req("GET", "/api/v1/auth/me", token=jwt_a)
    assert code == 200 and isinstance(me_a, dict) and me_a["username"] == f"acme-{suffix}"
    print("[OK] 3. GET /api/v1/auth/me")

    # 4. Flexible Brand Profile & Blocks
    code, initial_bundle = req("GET", "/api/v1/admin/brand", token=jwt_a)
    assert code == 200 and isinstance(initial_bundle, dict)
    assert initial_bundle["profile"] is None
    assert len(initial_bundle["missing_recommended"]) == 8

    code, bundle = req(
        "PUT",
        "/api/v1/admin/brand/profile",
        {
            "display_name": "Acme Corporation",
            "brand_stage": "established",
            "website_url": "https://example.com",
            "primary_color": "#0F172A",
            "secondary_color": "#38BDF8",
            "main_font": "Inter",
            "tagline": "Enterprise workflows, simplified.",
            "ai_summary_markdown": "## Executive Overview\nAcme builds enterprise tooling.",
        },
        token=jwt_a,
    )
    assert code == 200 and isinstance(bundle, dict) and bundle["profile"]["display_name"] == "Acme Corporation"

    code, bundle = req(
        "POST",
        "/api/v1/admin/brand/blocks",
        {
            "category": "identity",
            "key": "values",
            "label": "Core Values",
            "value_type": "tags",
            "value": ["Clarity", "Craftsmanship"],
        },
        token=jwt_a,
    )
    assert code == 200 and isinstance(bundle, dict) and len(bundle["blocks"]) == 1
    assert len(bundle["missing_recommended"]) == 7
    print("[OK] 4. Admin Brand Profile & Flexible Block upsert")

    # 5. Add 2 URL assets
    code, asset1 = req(
        "POST",
        "/api/v1/admin/assets/url",
        {
            "kind": "logo",
            "title": "Primary dark-mode wordmark",
            "description": "SVG wordmark for dark headers",
            "url": "https://cdn.acme.com/brand/logo-dark.svg",
        },
        token=jwt_a,
    )
    assert code == 201 and isinstance(asset1, dict)
    code, asset2 = req(
        "POST",
        "/api/v1/admin/assets/url",
        {
            "kind": "icon",
            "title": "Light icon mark",
            "description": "PNG favicon",
            "url": "https://cdn.acme.com/brand/icon-light.png",
        },
        token=jwt_a,
    )
    assert code == 201 and isinstance(asset2, dict)
    code, assets_list = req("GET", "/api/v1/admin/assets", token=jwt_a)
    assert code == 200 and isinstance(assets_list, list) and len(assets_list) == 2
    print("[OK] 5. Admin Assets create & list")

    # 6. Issue employee token & check /skills/BRAND.md
    code, emp_created = req("POST", "/api/v1/admin/employees", {"name": "alice@acme.com"}, token=jwt_a)
    assert code == 201 and isinstance(emp_created, dict)
    emp_token = emp_created["employee_token"]
    emp_id = emp_created["id"]
    with urllib.request.urlopen(f"{BASE_URL}/skills/BRAND.md", timeout=10) as resp:
        assert resp.status == 200
        brand_md = resp.read().decode("utf-8")
        assert "search_brand_assets" in brand_md and "brnd_emp_" not in brand_md
    print("[OK] 6. Employee token & /skills/BRAND.md")

    # 7. Token isolation + employee context/assets
    code, _ = req("GET", "/api/v1/admin/brand", token=emp_token)
    assert code == 401
    code, emp_ctx = req("GET", "/api/v1/employee/context", token=emp_token)
    assert code == 200 and isinstance(emp_ctx, dict) and emp_ctx["profile"]["primary_color"] == "#0F172A"
    code, emp_assets_dark = req("GET", "/api/v1/employee/assets?q=dark", token=emp_token)
    assert code == 200 and isinstance(emp_assets_dark, list) and len(emp_assets_dark) == 1
    print("[OK] 7. Employee context, asset search & scheme isolation")

    # 8. Dynamic change requests (new custom token + profile update)
    code, req1 = req(
        "POST",
        "/api/v1/employee/requests",
        {
            "target_scope": "block",
            "category": "design_tokens",
            "key": "card_radius",
            "label": "Card Radius",
            "value_type": "text",
            "proposed_value": "16px",
            "reason": "Match mobile cards",
        },
        token=emp_token,
    )
    assert code == 201 and isinstance(req1, dict)

    code, approved = req("POST", f"/api/v1/admin/requests/{req1['id']}/approve", token=jwt_a)
    assert code == 200 and isinstance(approved, dict)
    assert any(b["category"] == "design_tokens" and b["key"] == "card_radius" for b in approved["blocks"])
    print("[OK] 8. Dynamic Change Request approve adds new block")

    # 9. Cleanup asset & revoke token
    code, _ = req("DELETE", f"/api/v1/admin/assets/{asset2['id']}", token=jwt_a)
    assert code == 204
    code, _ = req("DELETE", f"/api/v1/admin/employees/{emp_id}", token=jwt_a)
    assert code == 204
    code, _ = req("GET", "/api/v1/employee/context", token=emp_token)
    assert code == 401
    print("[OK] 9. Asset delete & token revocation")
    print("ALL SMOKE TESTS PASSED!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("SMOKE TEST FAILED:", exc, file=sys.stderr)
        sys.exit(1)
