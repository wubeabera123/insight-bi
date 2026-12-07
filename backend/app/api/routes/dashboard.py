import uuid
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status

from app.api.deps import Audit, CurrentMembership, DbSession
from app.models import DashboardTile
from app.schemas.dashboard import TileCreate, TileDataOut, TileOut, TileUpdate
from app.services.dashboard import (
    TileError,
    create_tile,
    delete_tile,
    get_tile,
    list_tiles,
    run_tile,
    update_tile,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _http(exc: TileError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.get("/tiles", response_model=list[TileOut])
def tiles(db: DbSession, membership: CurrentMembership) -> list[DashboardTile]:
    """The organization's dashboard, in display order."""
    return list_tiles(db, membership)


@router.post("/tiles", response_model=TileOut, status_code=status.HTTP_201_CREATED)
def add_tile(data: TileCreate, db: DbSession, membership: CurrentMembership, record: Audit) -> DashboardTile:
    """Save an answered question to the dashboard."""
    try:
        tile = create_tile(db, membership, data.log_id, data.title)
    except TileError as exc:
        raise _http(exc)
    record("tile.added", tile, tile.title)
    return tile


@router.get("/tiles/{tile_id}/data", response_model=TileDataOut)
def tile_data(tile_id: uuid.UUID, db: DbSession, membership: CurrentMembership) -> dict:
    """Latest data for a tile: re-runs its saved SQL (no AI call)."""
    try:
        return asdict(run_tile(db, membership, get_tile(db, membership, tile_id)))
    except TileError as exc:
        raise _http(exc)


@router.patch("/tiles/{tile_id}", response_model=TileOut)
def edit_tile(
    tile_id: uuid.UUID, data: TileUpdate, db: DbSession, membership: CurrentMembership, record: Audit
) -> DashboardTile:
    """Rename a tile, or move it up/down."""
    try:
        tile = get_tile(db, membership, tile_id)
        before = tile.title
        tile = update_tile(db, membership, tile, data.title, data.move)
    except TileError as exc:
        raise _http(exc)
    if tile.title != before:  # moving tiles around is not worth an entry
        record("tile.renamed", tile, tile.title, **{"from": before, "to": tile.title})
    return tile


@router.delete("/tiles/{tile_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_tile(tile_id: uuid.UUID, db: DbSession, membership: CurrentMembership, record: Audit) -> None:
    try:
        tile = get_tile(db, membership, tile_id)
        delete_tile(db, membership, tile)
    except TileError as exc:
        raise _http(exc)
    record("tile.deleted", tile, tile.title)
