"""Dashboard tiles: saved answers that refresh by re-running their validated SQL (no AI call)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.executor import QueryExecutionError, execute_readonly
from app.ai.sql_guard import UnsafeSQLError, validate_sql
from app.services.access import Restrictions, org_restrictions
from app.core.config import get_settings
from app.models import DashboardTile, Dataset, Membership, QueryLog, Role

MAX_TILES_PER_ORG = 30


class TileError(Exception):
    """A user-facing problem (not found, not allowed, limit reached...)."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


@dataclass
class TileData:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    refreshed_at: datetime


def list_tiles(db: Session, membership: Membership) -> list[DashboardTile]:
    return list(
        db.scalars(
            select(DashboardTile)
            .where(DashboardTile.organization_id == membership.organization_id)
            .order_by(DashboardTile.position, DashboardTile.created_at)
        )
    )


def get_tile(db: Session, membership: Membership, tile_id: uuid.UUID) -> DashboardTile:
    tile = db.scalar(
        select(DashboardTile).where(
            DashboardTile.id == tile_id, DashboardTile.organization_id == membership.organization_id
        )
    )
    if tile is None:
        raise TileError("Tile not found", 404)
    return tile


def create_tile(db: Session, membership: Membership, log_id: uuid.UUID, title: str | None) -> DashboardTile:
    """Saves a successful answer from History/Ask as a tile."""
    log = db.scalar(
        select(QueryLog).where(QueryLog.id == log_id, QueryLog.organization_id == membership.organization_id)
    )
    if log is None:
        raise TileError("Answer not found", 404)
    if log.status != "success" or not log.sql:
        raise TileError("Only answered questions (with data) can be saved to the dashboard", 400)
    count = db.scalar(
        select(func.count()).select_from(DashboardTile).where(DashboardTile.organization_id == membership.organization_id)
    )
    if count >= MAX_TILES_PER_ORG:
        raise TileError(f"The dashboard can hold at most {MAX_TILES_PER_ORG} tiles. Remove one first.", 403)
    last = db.scalar(
        select(func.max(DashboardTile.position)).where(DashboardTile.organization_id == membership.organization_id)
    )
    tile = DashboardTile(
        organization_id=membership.organization_id,
        created_by_id=membership.user_id,
        title=(title or log.full_question).strip()[:200],
        question=log.full_question,
        sql=log.sql,
        dataset_ids=list(log.dataset_ids or []),
        position=(last if last is not None else -1) + 1,
    )
    db.add(tile)
    db.commit()
    db.refresh(tile)
    return tile


def run_tile(db: Session, membership: Membership, tile: DashboardTile) -> TileData:
    """The tile as this person may see it (restricted columns removed or refused)."""
    return run_tile_for_org(db, membership.organization_id, tile, org_restrictions(db, membership))


def run_tile_for_org(
    db: Session, organization_id: uuid.UUID, tile: DashboardTile, restrictions: Restrictions | None = None
) -> TileData:
    """Re-runs the saved SQL on the latest data, re-checked by the SQL guard every time
    (a dataset deleted since saving makes the query invalid instead of erroring later).
    Takes the organization id so scheduled reports (no signed-in user) can use it too."""
    if tile.organization_id != organization_id:
        raise TileError("Tile not found", 404)
    settings = get_settings()
    allowed = set(db.scalars(select(Dataset.table_name).where(Dataset.organization_id == organization_id)))
    if restrictions and restrictions.blocks(tile.sql, star=False):  # `SELECT *` just loses the hidden columns
        raise TileError("This tile uses columns you don't have access to", 403)
    try:
        sql = validate_sql(tile.sql, allowed, settings.query_max_rows)
        if restrictions:
            sql = restrictions.apply(sql)
        data = execute_readonly(organization_id, sql, settings.query_max_rows, settings.query_timeout_ms)
    except UnsafeSQLError:
        raise TileError("This tile's data is no longer available (was a dataset deleted?)", 409)
    except QueryExecutionError as exc:
        raise TileError(f"Could not refresh this tile: {exc}", 409)
    return TileData(
        columns=data.columns,
        rows=jsonable_encoder(data.rows),
        row_count=len(data.rows),
        truncated=data.truncated,
        refreshed_at=datetime.now(UTC),
    )


def update_tile(
    db: Session, membership: Membership, tile: DashboardTile, title: str | None, move: str | None
) -> DashboardTile:
    if title is not None:
        tile.title = title.strip()[:200] or tile.title
    if move in ("up", "down"):
        tiles = list_tiles(db, membership)
        i = next(i for i, t in enumerate(tiles) if t.id == tile.id)
        j = i - 1 if move == "up" else i + 1
        if 0 <= j < len(tiles):
            tiles[i], tiles[j] = tiles[j], tiles[i]
            for position, t in enumerate(tiles):  # renumber 0..n-1: no gaps, no ties
                t.position = position
    db.commit()
    db.refresh(tile)
    return tile


def delete_tile(db: Session, membership: Membership, tile: DashboardTile) -> None:
    """Anyone may remove their own tiles; owners and admins may remove any."""
    if tile.created_by_id != membership.user_id and membership.role not in (Role.owner, Role.admin):
        raise TileError("Only the person who added this tile, or an admin, can remove it", 403)
    db.delete(tile)
    db.commit()
