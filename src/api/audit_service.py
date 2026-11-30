
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


ALLOWED_ACTOR_ROLES = {
    "hr",
    "it",
    "finance",
    "system",
}


def _require_text(
    value: Any,
    field_name: str,
    max_length: int = 200,
) -> str:
    """Validate a required text field."""

    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")

    cleaned = value.strip()

    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")

    if len(cleaned) > max_length:
        raise ValueError(
            f"{field_name} must not exceed {max_length} characters."
        )

    return cleaned


def _to_utc_string(value: datetime) -> str:
    """Convert a timezone-aware datetime to UTC ISO 8601."""

    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(
            "timestamp must include timezone information."
        )

    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def build_audit_item(
    *,
    departure_id: str,
    action: str,
    actor_sub: str,
    actor_role: str,
    timestamp: datetime,
    details: Mapping[str, Any] | None = None,
    audit_id: str | None = None,
) -> dict[str, Any]:
    """
    Build one append-only audit record for DynamoDB.

    This function only constructs the record.
    It does not write or update data in AWS.
    """

    departure_id = _require_text(
        departure_id,
        "departure_id",
        36,
    )

    action = _require_text(
        action,
        "action",
        64,
    )

    # Action names use uppercase letters, numbers and underscores.
    if not all(
        character in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
        for character in action
    ):
        raise ValueError(
            "action must use uppercase letters, numbers "
            "and underscores."
        )

    actor_sub = _require_text(
        actor_sub,
        "actor_sub",
        128,
    )

    actor_role = _require_text(
        actor_role,
        "actor_role",
        32,
    ).lower()

    if actor_role not in ALLOWED_ACTOR_ROLES:
        raise ValueError(
            f"Invalid actor_role: {actor_role}"
        )

    timestamp_text = _to_utc_string(timestamp)

    if audit_id is None:
        audit_id = uuid4().hex
    else:
        audit_id = _require_text(
            audit_id,
            "audit_id",
            64,
        )

    if details is None:
        audit_details = {}
    elif isinstance(details, Mapping):
        audit_details = dict(details)
    else:
        raise ValueError(
            "details must be a mapping or None."
        )

    for key in audit_details:
        if not isinstance(key, str) or not key.strip():
            raise ValueError(
                "Every details key must be a non-empty string."
            )

    return {
        "PK": f"DEP#{departure_id}",
        "SK": (
            f"AUDIT#{timestamp_text}#{audit_id}"
        ),
        "entityType": "AUDIT",
        "departureId": departure_id,
        "auditId": audit_id,
        "action": action,
        "actorSub": actor_sub,
        "actorRole": actor_role,
        "timestamp": timestamp_text,
        "details": audit_details,
    }
