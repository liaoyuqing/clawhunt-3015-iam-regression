"""响应序列化：对外只暴露字符串 id，不泄漏内部整形或 ORM 对象。"""

from __future__ import annotations

from typing import Any

from ..models import ProbeRecord


def record_payload(record: ProbeRecord) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "record_key": record.record_key,
        "title": record.title,
        "stage": record.stage,
        "amount_cents": record.amount_cents,
        "site_id": str(record.site_id),
        "owner_id": str(record.owner_id),
        "assigned_to": str(record.assigned_to) if record.assigned_to else None,
        "created_by": str(record.created_by),
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }
