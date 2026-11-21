"""Authenticated, read-only storage summary."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from ..storage.maintenance import inspect_storage

STATUS_PATH = "/api/v1/maintenance"


class RetentionReceipt(BaseModel):
    id: UUID
    cutoff: datetime
    trace_count: int
    span_count: int
    applied_at: datetime


class StorageSummary(BaseModel):
    status: Literal["ready", "uninitialized", "migration_required", "unsupported_schema",
                    "schema_incomplete", "database_unavailable", "recovery_read_only"]
    applied_versions: list[int]
    expected_versions: list[int]
    span_storage_bytes: int | None
    oldest_received_at: datetime | None
    restored_at: datetime | None
    last_retention: RetentionReceipt | None


def install_routes(app, store):
    @app.get(STATUS_PATH, response_model=StorageSummary)
    def maintenance_status():
        return inspect_storage(store)
