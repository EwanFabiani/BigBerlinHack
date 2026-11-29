"""Public asset file-serving endpoint."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse

from app.auth import DbSession
from app.config import get_settings
from app.models import BrandAsset

router = APIRouter(prefix="/api/v1/assets", tags=["Brand Assets"])


@router.get("/{asset_id}/file", include_in_schema=False)
def download_brand_asset_file(asset_id: UUID, session: DbSession) -> FileResponse:
    """Serve an uploaded BrandAsset file safely from UPLOAD_DIR."""
    asset = session.get(BrandAsset, asset_id)
    if asset is None or not asset.storage_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Uploaded asset file not found",
        )

    upload_root = Path(get_settings().upload_dir).resolve()
    target = (upload_root / asset.storage_path).resolve()
    if not target.is_relative_to(upload_root) or not target.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset file is missing on disk",
        )

    return FileResponse(path=target, media_type=asset.mime_type, filename=asset.title)
