"""Read-only analytics for the admin dashboard: how much brand context exists, who uses it, which skills are stored.

Everything is derived from existing tables and the company workspace folder. Nothing is stored here.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Query
from sqlmodel import col, select

from app.auth import CurrentCompany, DbSession
from app.brand_catalog import RECOMMENDED_BRAND_BLOCKS
from app.models import BrandAsset, BrandBlock, BrandChangeRequest, BrandProfile, Employee
from app.routers.workspace_files import DEFAULT_SKILLS_FOLDER, build_workspace_tree, ensure_company_workspace

router = APIRouter(prefix="/api/v1/admin/analytics", tags=["Analytics"])


def _day(value: datetime | str | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).date()


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _skill_title(company_root: Path, rel_path: str, fallback: str) -> str:
    try:
        with (company_root / rel_path).open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh.read(4096).splitlines():
                s = line.strip()
                if s.startswith("# "):
                    return s[2:].strip()[:80]
                if s.lower().startswith("name:"):
                    return s[5:].strip().strip("\"'")[:80]
    except OSError:
        pass
    return fallback


@router.get("")
def get_analytics(
    company: CurrentCompany,
    session: DbSession,
    days: int = Query(30, ge=7, le=180),
) -> dict:
    cid = company.id
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)

    blocks = session.exec(select(BrandBlock).where(BrandBlock.company_id == cid)).all()
    assets = session.exec(select(BrandAsset).where(BrandAsset.company_id == cid)).all()
    employees = session.exec(
        select(Employee).where(Employee.company_id == cid).order_by(col(Employee.created_at).desc())
    ).all()
    requests = session.exec(
        select(BrandChangeRequest)
        .where(BrandChangeRequest.company_id == cid)
        .order_by(col(BrandChangeRequest.created_at).desc())
    ).all()
    profile = session.get(BrandProfile, cid)

    tree = build_workspace_tree(cid)
    company_root = ensure_company_workspace(cid)
    files = tree.files
    skills_prefix = DEFAULT_SKILLS_FOLDER + "/"
    skill_files = [f for f in files if f.path.startswith(skills_prefix)]
    markdown = [f for f in files if f.is_markdown]
    skill_md = [f for f in skill_files if f.is_markdown]

    # Context timeline: cumulative items per day (blocks by last update, assets by creation, files by mtime).
    events: dict[str, list[date]] = {
        "blocks": [d for d in (_day(b.updated_at) for b in blocks) if d],
        "assets": [d for d in (_day(a.created_at) for a in assets) if d],
        "files": [d for d in (_day(f.updated_at) for f in files) if d],
    }
    timeline = []
    for i in range(days):
        d = start + timedelta(days=i)
        row = {"date": d.isoformat()}
        for kind, dates in events.items():
            row[kind] = sum(1 for x in dates if x <= d)
        row["total"] = row["blocks"] + row["assets"] + row["files"]
        timeline.append(row)

    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        b = sum(1 for x in events["blocks"] if x == d)
        a = sum(1 for x in events["assets"] if x == d)
        f = sum(1 for x in events["files"] if x == d)
        r = sum(1 for q in requests if _day(q.created_at) == d)
        week.append({"date": d.isoformat(), "weekday": d.strftime("%a"), "blocks": b, "assets": a,
                     "files": f, "requests": r, "total": b + a + f})

    pending_by_emp: dict = defaultdict(int)
    for q in requests:
        pending_by_emp[q.employee_id] += 1
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    emp_items = []
    active = 0
    for e in employees:
        last = e.last_used_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if e.revoked_at is not None:
            status = "revoked"
        elif last is not None and last >= cutoff:
            status = "active"
            active += 1
        else:
            status = "idle"
        emp_items.append({
            "id": str(e.id), "name": e.name, "phone_number": e.phone_number,
            "phone_verified": bool(e.phone_verified_at), "token_prefix": e.token_prefix,
            "status": status, "created_at": _iso(e.created_at),
            "last_used_at": _iso(e.last_used_at),
            "pending_requests": pending_by_emp.get(e.id, 0),
        })
    emp_name = {e.id: e.name for e in employees}

    essentials_total = len(RECOMMENDED_BRAND_BLOCKS)
    have = {(b.category, b.key) for b in blocks}
    essentials_filled = sum(1 for item in RECOMMENDED_BRAND_BLOCKS if (item[0], item[1]) in have)

    return {
        "generated_at": _iso(datetime.now(timezone.utc)),
        "brand_name": profile.display_name if profile else company.username,
        "website_url": profile.website_url if profile else None,
        "context": {
            "blocks": len(blocks), "assets": len(assets), "files": len(files),
            "total": len(blocks) + len(assets) + len(files),
            "essentials_filled": essentials_filled, "essentials_total": essentials_total,
            "timeline": timeline, "week": week,
        },
        "files": {
            "total": len(files), "markdown": len(markdown), "skills": len(skill_md),
            "other_markdown": len(markdown) - len(skill_md), "non_markdown": len(files) - len(markdown),
            "skill_items": [
                {"name": f.name, "path": f.path, "title": _skill_title(company_root, f.path, f.name),
                 "size_bytes": f.size_bytes, "updated_at": f.updated_at}
                for f in skill_md
            ],
        },
        "employees": {"total": len(employees), "active_7d": active, "items": emp_items},
        "requests": {
            "pending": len(requests),
            "items": [
                {"id": str(q.id), "employee_name": emp_name.get(q.employee_id, "Unknown"),
                 "category": q.category, "key": q.key, "label": q.label, "action": q.action,
                 "reason": q.reason, "created_at": _iso(q.created_at)}
                for q in requests
            ],
        },
    }
