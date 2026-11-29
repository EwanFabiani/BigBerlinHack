"""Local folder-based company file storage (with default `skills/` folder) + Admin Files API."""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from app.auth import CurrentCompany
from app.config import get_settings
from app.schemas import (
    EmployeeMarkdownFilesResponse,
    EmployeeSkillsResponse,
    EmployeeWorkspaceBrowseResponse,
    WorkspaceFileDetailResponse,
    WorkspaceFileItem,
    WorkspaceFolderCreateRequest,
    WorkspaceFolderItem,
    WorkspaceTextFileUpsertRequest,
    WorkspaceTreeResponse,
)

router = APIRouter(prefix="/api/v1/admin/files", tags=["Workspace Files"])

DEFAULT_SKILLS_FOLDER = "skills"
MAX_UPLOAD_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_READ_BYTES = 512 * 1024

_MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdx"}
_TEXT_EXTENSIONS = _MARKDOWN_EXTENSIONS | {
    ".txt",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".csv",
    ".svg",
    ".html",
    ".css",
    ".js",
    ".ts",
    ".py",
    ".xml",
}
_FORBIDDEN_CHARS_RE = re.compile(r'[<>:"|?*\x00-\x1f]')


def get_workspace_files_root() -> Path:
    """Resolve the local base directory where per-company workspace folders live."""
    configured = (os.getenv("WORKSPACE_FILES_DIR") or get_settings().workspace_files_dir or "").strip()
    if configured:
        root = Path(configured)
    else:
        root = Path(__file__).resolve().parent.parent.parent / "workspace_files"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def ensure_company_workspace(company_id: UUID) -> Path:
    """Ensure `<root>/<company_id>/skills/` exists on disk and return the company root."""
    company_root = (get_workspace_files_root() / str(company_id)).resolve()
    (company_root / DEFAULT_SKILLS_FOLDER).mkdir(parents=True, exist_ok=True)
    return company_root


def normalize_rel_path(raw_path: str, *, allow_empty: bool = False) -> str:
    """Normalize and validate a relative POSIX-style workspace path against traversal."""
    cleaned = (raw_path or "").strip().replace("\\", "/").strip("/")
    if not cleaned:
        if allow_empty:
            return ""
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path cannot be empty.",
        )

    parts: list[str] = []
    for seg in cleaned.split("/"):
        s = seg.strip()
        if not s or s in (".", "..") or s.startswith(".") or _FORBIDDEN_CHARS_RE.search(s):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid path segment: '{seg}'.",
            )
        parts.append(s)

    if len(parts) > 12:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Folder depth exceeds maximum supported depth (12).",
        )
    return "/".join(parts)


def resolve_safe_path(company_root: Path, rel_path: str, *, allow_empty: bool = False) -> tuple[str, Path]:
    """Validate and resolve a path strictly inside `company_root`."""
    norm = normalize_rel_path(rel_path, allow_empty=allow_empty)
    target = company_root if not norm else (company_root / norm).resolve()
    if target != company_root and company_root not in target.parents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid path outside workspace root.",
        )
    return norm, target


def _safe_upload_filename(raw_name: str, index: int) -> str:
    base = Path((raw_name or "").replace("\\", "/")).name.strip()
    cleaned = _FORBIDDEN_CHARS_RE.sub("_", base).lstrip(".")
    if not cleaned or cleaned in (".", ".."):
        cleaned = f"file-{index + 1}"
    return cleaned[:180]


def _format_mtime(stat_mtime: float) -> str:
    return datetime.fromtimestamp(stat_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_item_from_path(company_root: Path, file_path: Path) -> WorkspaceFileItem:
    rel = file_path.relative_to(company_root).as_posix()
    parent_rel = file_path.parent.relative_to(company_root).as_posix()
    folder = "" if parent_rel == "." else parent_rel
    ext = file_path.suffix.lower()
    st = file_path.stat()
    is_md = ext in _MARKDOWN_EXTENSIONS
    is_txt = ext in _TEXT_EXTENSIONS
    if not is_txt and st.st_size <= MAX_TEXT_READ_BYTES:
        try:
            with file_path.open("rb") as fh:
                sample = fh.read(4096)
            is_txt = b"\x00" not in sample
        except OSError:
            is_txt = False
    return WorkspaceFileItem(
        path=rel,
        name=file_path.name,
        folder=folder,
        extension=ext.lstrip("."),
        size_bytes=st.st_size,
        is_markdown=is_md,
        is_text=is_txt,
        updated_at=_format_mtime(st.st_mtime),
    )


def _read_text_content(file_path: Path, item: WorkspaceFileItem) -> str | None:
    if not item.is_text or item.size_bytes > MAX_TEXT_READ_BYTES:
        return None
    try:
        return file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _to_detail_response(company_root: Path, file_path: Path, *, include_content: bool = True) -> WorkspaceFileDetailResponse:
    item = _file_item_from_path(company_root, file_path)
    content = _read_text_content(file_path, item) if include_content else None
    return WorkspaceFileDetailResponse(**item.model_dump(), content=content)


def build_workspace_tree(company_id: UUID) -> WorkspaceTreeResponse:
    """Scan `<root>/<company_id>` and return sorted folder and file lists."""
    company_root = ensure_company_workspace(company_id)
    folders: list[WorkspaceFolderItem] = []
    files: list[WorkspaceFileItem] = []

    for dirpath, dirnames, filenames in os.walk(company_root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        cur = Path(dirpath)
        rel_dir = cur.relative_to(company_root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir

        if rel_dir:
            parent_rel = cur.parent.relative_to(company_root).as_posix()
            parent = "" if parent_rel == "." else parent_rel
            folders.append(
                WorkspaceFolderItem(
                    path=rel_dir,
                    name=cur.name,
                    parent=parent,
                    depth=len(rel_dir.split("/")),
                    is_default=(rel_dir == DEFAULT_SKILLS_FOLDER),
                    file_count=sum(1 for f in filenames if not f.startswith(".") and (cur / f).is_file()),
                    subfolder_count=len(dirnames),
                )
            )

        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = cur / fname
            if fpath.is_file():
                files.append(_file_item_from_path(company_root, fpath))

    folders.sort(key=lambda f: (0 if f.path == DEFAULT_SKILLS_FOLDER else 1, f.path.lower()))
    files.sort(key=lambda f: (f.folder.lower(), f.name.lower()))
    return WorkspaceTreeResponse(folders=folders, files=files)


# --- Admin Workspace Files Endpoints ---


@router.get(
    "/tree",
    response_model=WorkspaceTreeResponse,
    status_code=status.HTTP_200_OK,
)
def get_workspace_tree(current_company: CurrentCompany) -> WorkspaceTreeResponse:
    return build_workspace_tree(current_company.id)


@router.post(
    "/folders",
    response_model=WorkspaceTreeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_workspace_folder(
    payload: WorkspaceFolderCreateRequest,
    current_company: CurrentCompany,
) -> WorkspaceTreeResponse:
    company_root = ensure_company_workspace(current_company.id)
    _, target = resolve_safe_path(company_root, payload.path)
    if target.exists() and target.is_file():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A file already exists at that path.",
        )
    target.mkdir(parents=True, exist_ok=True)
    return build_workspace_tree(current_company.id)


@router.put(
    "/text",
    response_model=WorkspaceFileDetailResponse,
    status_code=status.HTTP_200_OK,
)
def upsert_workspace_text_file(
    payload: WorkspaceTextFileUpsertRequest,
    current_company: CurrentCompany,
) -> WorkspaceFileDetailResponse:
    company_root = ensure_company_workspace(current_company.id)
    _, target = resolve_safe_path(company_root, payload.path)
    if target.exists() and target.is_dir():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A folder already exists at that path.",
        )
    raw = payload.content.encode("utf-8")
    if len(raw) > MAX_UPLOAD_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Text file content exceeds the 20 MB limit.",
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return _to_detail_response(company_root, target, include_content=True)


@router.post(
    "/upload",
    response_model=WorkspaceTreeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_workspace_files(
    current_company: CurrentCompany,
    files: Annotated[list[UploadFile], File()],
    folder: Annotated[str, Form()] = "",
) -> WorkspaceTreeResponse:
    company_root = ensure_company_workspace(current_company.id)
    folder_norm, dest_dir = resolve_safe_path(company_root, folder, allow_empty=True)
    if dest_dir.exists() and dest_dir.is_file():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Destination folder conflicts with an existing file.",
        )
    dest_dir.mkdir(parents=True, exist_ok=True)

    saved_any = False
    for idx, upload in enumerate(files):
        try:
            data = await upload.read()
        finally:
            await upload.close()

        if len(data) > MAX_UPLOAD_FILE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{upload.filename}' exceeds the 20 MB limit.",
            )
        safe_name = _safe_upload_filename(upload.filename or "", idx)
        rel_target = f"{folder_norm}/{safe_name}" if folder_norm else safe_name
        _, file_path = resolve_safe_path(company_root, rel_target)
        if file_path.exists() and file_path.is_dir():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot overwrite folder '{rel_target}' with a file.",
            )
        file_path.write_bytes(data)
        saved_any = True

    if not saved_any:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one file to upload.",
        )

    return build_workspace_tree(current_company.id)


@router.get(
    "/content",
    response_model=WorkspaceFileDetailResponse,
    status_code=status.HTTP_200_OK,
)
def get_workspace_file_content(
    current_company: CurrentCompany,
    path: str = Query(..., min_length=1),
) -> WorkspaceFileDetailResponse:
    company_root = ensure_company_workspace(current_company.id)
    _, target = resolve_safe_path(company_root, path)
    if not target.exists() or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found.",
        )
    return _to_detail_response(company_root, target, include_content=True)


@router.get(
    "/download",
    status_code=status.HTTP_200_OK,
)
def download_workspace_file(
    current_company: CurrentCompany,
    path: str = Query(..., min_length=1),
) -> FileResponse:
    company_root = ensure_company_workspace(current_company.id)
    _, target = resolve_safe_path(company_root, path)
    if not target.exists() or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found.",
        )
    return FileResponse(path=target, filename=target.name)


@router.delete(
    "/item",
    response_model=WorkspaceTreeResponse,
    status_code=status.HTTP_200_OK,
)
def delete_workspace_item(
    current_company: CurrentCompany,
    path: str = Query(..., min_length=1),
) -> WorkspaceTreeResponse:
    company_root = ensure_company_workspace(current_company.id)
    norm, target = resolve_safe_path(company_root, path)
    if not norm or norm.lower() == DEFAULT_SKILLS_FOLDER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The default 'skills' folder cannot be deleted.",
        )
    if not target.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File or folder not found.",
        )
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return build_workspace_tree(current_company.id)


# --- Employee Read-Only Helpers (Used by Employee API & MCP Server) ---


def list_company_skills(
    company_id: UUID,
    *,
    skill_path: str | None = None,
    include_content: bool = True,
) -> EmployeeSkillsResponse:
    """Return skill files from `<company_root>/skills/` (all files or one specific skill)."""
    company_root = ensure_company_workspace(company_id)
    skills_root = (company_root / DEFAULT_SKILLS_FOLDER).resolve()

    if skill_path and skill_path.strip():
        rel = normalize_rel_path(skill_path)
        if rel != DEFAULT_SKILLS_FOLDER and not rel.startswith(f"{DEFAULT_SKILLS_FOLDER}/"):
            rel = f"{DEFAULT_SKILLS_FOLDER}/{rel}"
        _, target = resolve_safe_path(company_root, rel)
        if not target.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Skill '{skill_path.strip()}' not found in skills folder.",
            )
        if target.is_file():
            items = [_to_detail_response(company_root, target, include_content=include_content)]
            return EmployeeSkillsResponse(folder=rel, count=len(items), skills=items)
        search_dir = target
        folder_label = rel
    else:
        search_dir = skills_root
        folder_label = DEFAULT_SKILLS_FOLDER

    skill_files: list[WorkspaceFileDetailResponse] = []
    if search_dir.exists() and search_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(search_dir):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            cur = Path(dirpath)
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                fpath = cur / fname
                if fpath.is_file():
                    skill_files.append(_to_detail_response(company_root, fpath, include_content=include_content))

    skill_files.sort(key=lambda item: item.path.lower())
    return EmployeeSkillsResponse(folder=folder_label, count=len(skill_files), skills=skill_files)


def list_company_markdown_files(
    company_id: UUID,
    *,
    folder: str | None = None,
    query: str | None = None,
    include_content: bool = True,
) -> EmployeeMarkdownFilesResponse:
    """Return `.md`/`.markdown`/`.mdx` files across the company workspace or inside a subfolder."""
    company_root = ensure_company_workspace(company_id)
    folder_norm, search_root = resolve_safe_path(company_root, folder or "", allow_empty=True)
    if not search_root.exists() or not search_root.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Folder '{folder_norm}' not found.",
        )

    needle = (query or "").strip().lower()
    matching_folders: list[str] = []
    md_files: list[WorkspaceFileDetailResponse] = []

    for dirpath, dirnames, filenames in os.walk(search_root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        cur = Path(dirpath)
        rel_dir = cur.relative_to(company_root).as_posix()
        if rel_dir != ".":
            matching_folders.append(rel_dir)

        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = cur / fname
            if not fpath.is_file() or fpath.suffix.lower() not in _MARKDOWN_EXTENSIONS:
                continue
            detail = _to_detail_response(company_root, fpath, include_content=include_content)
            if needle:
                haystack = f"{detail.path}\n{detail.content or ''}".lower()
                if needle not in haystack:
                    continue
            md_files.append(detail)

    matching_folders.sort(key=lambda p: (0 if p == DEFAULT_SKILLS_FOLDER else 1, p.lower()))
    md_files.sort(key=lambda item: item.path.lower())
    return EmployeeMarkdownFilesResponse(
        folder=folder_norm or "/",
        count=len(md_files),
        folders=matching_folders,
        files=md_files,
    )


def browse_or_read_company_path(
    company_id: UUID,
    *,
    path: str | None = None,
) -> EmployeeWorkspaceBrowseResponse:
    """List a folder's immediate contents or fetch a specific file from the company workspace."""
    company_root = ensure_company_workspace(company_id)
    norm, target = resolve_safe_path(company_root, path or "", allow_empty=True)
    if not target.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace path '{norm}' not found.",
        )

    if target.is_file():
        detail = _to_detail_response(company_root, target, include_content=True)
        return EmployeeWorkspaceBrowseResponse(
            kind="file",
            path=norm,
            file=detail,
        )

    subfolders: list[WorkspaceFolderItem] = []
    files: list[WorkspaceFileItem] = []
    for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            rel_entry = entry.relative_to(company_root).as_posix()
            sub_entries = [p for p in entry.iterdir() if not p.name.startswith(".")]
            subfolders.append(
                WorkspaceFolderItem(
                    path=rel_entry,
                    name=entry.name,
                    parent=norm,
                    depth=len(rel_entry.split("/")),
                    is_default=(rel_entry == DEFAULT_SKILLS_FOLDER),
                    file_count=sum(1 for p in sub_entries if p.is_file()),
                    subfolder_count=sum(1 for p in sub_entries if p.is_dir()),
                )
            )
        elif entry.is_file():
            files.append(_file_item_from_path(company_root, entry))

    subfolders.sort(key=lambda f: (0 if f.path == DEFAULT_SKILLS_FOLDER else 1, f.name.lower()))
    return EmployeeWorkspaceBrowseResponse(
        kind="directory",
        path=norm or "/",
        folders=subfolders,
        files=files,
    )
