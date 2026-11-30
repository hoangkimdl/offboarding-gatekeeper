
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from .task_service import (
    build_task_items,
    validate_task_definitions,
)


class DepartureConflictError(Exception):
    """Raised when a departure record already exists."""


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


def _parse_last_working_date(value: date | str) -> date:
    """Parse the employee's last working date."""

    if isinstance(value, datetime):
        raise ValueError(
            "last_working_date must be a date, not a datetime."
        )

    if isinstance(value, date):
        return value

    if not isinstance(value, str):
        raise ValueError(
            "last_working_date must use YYYY-MM-DD format."
        )

    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            "last_working_date must use YYYY-MM-DD format."
        ) from exc


def _to_utc_string(value: datetime) -> str:
    """Convert a timezone-aware datetime to UTC ISO 8601."""

    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("Datetime must include timezone information.")

    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def build_departure_records(
    *,
    employee_id: str,
    employee_name: str,
    department: str,
    last_working_date: date | str,
    actor_sub: str,
    actor_role: str,
    task_definitions: list[dict[str, Any]],
    job_title: str | None = None,
    departure_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Build one departure META, eight TASK records,
    and one initial AUDIT record.

    This function does not write to AWS.
    """

    employee_id = _require_text(
        employee_id, "employee_id", 64
    )
    employee_name = _require_text(
        employee_name, "employee_name", 150
    )
    department = _require_text(
        department, "department", 100
    )
    actor_sub = _require_text(
        actor_sub, "actor_sub", 128
    )
    actor_role = _require_text(
        actor_role, "actor_role", 32
    ).lower()

    if actor_role != "hr":
        raise ValueError(
            "Only the HR role can create a departure."
        )

    if job_title is not None:
        job_title = _require_text(
            job_title, "job_title", 100
        )

    parsed_last_working_date = _parse_last_working_date(
        last_working_date
    )

    created_at = now or datetime.now(timezone.utc)
    created_at_text = _to_utc_string(created_at)

    if departure_id is None:
        departure_id = f"dep_{uuid4().hex}"
    else:
        departure_id = _require_text(
            departure_id, "departure_id", 36
        )

    validate_task_definitions(task_definitions)

    task_items = build_task_items(
        departure_id=departure_id,
        last_working_date=parsed_last_working_date,
        created_at=created_at,
        task_definitions=task_definitions,
    )

    total_tasks = len(task_items)

    departure_item = {
        "PK": f"DEP#{departure_id}",
        "SK": "META",
        "entityType": "DEPARTURE",
        "departureId": departure_id,
        "employeeId": employee_id,
        "employeeName": employee_name,
        "department": department,
        "lastWorkingDate": parsed_last_working_date.isoformat(),
        "status": "OPEN",
        "totalTasks": total_tasks,
        "openCount": total_tasks,
        "createdAt": created_at_text,
        "updatedAt": created_at_text,
        "createdBySub": actor_sub,
        "createdByRole": actor_role,
    }

    if job_title is not None:
        departure_item["jobTitle"] = job_title

    audit_id = uuid4().hex

    audit_item = {
        "PK": f"DEP#{departure_id}",
        "SK": f"AUDIT#{created_at_text}#{audit_id}",
        "entityType": "AUDIT",
        "departureId": departure_id,
        "auditId": audit_id,
        "action": "DEPARTURE_CREATED",
        "actorSub": actor_sub,
        "actorRole": actor_role,
        "timestamp": created_at_text,
        "details": {
            "totalTasks": total_tasks,
            "initialOpenCount": total_tasks,
        },
    }

    return {
        "departure": departure_item,
        "tasks": task_items,
        "audit": audit_item,
    }


def _serialize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Convert Python values into DynamoDB AttributeValue format."""

    try:
        from boto3.dynamodb.types import TypeSerializer
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is required to write records to DynamoDB. "
            "Install it using: python -m pip install boto3"
        ) from exc

    serializer = TypeSerializer()

    return {
        key: serializer.serialize(value)
        for key, value in item.items()
    }


def build_transact_items(
    *,
    table_name: str,
    records: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build the ten conditional Put operations for DynamoDB."""

    table_name = _require_text(
        table_name, "table_name", 255
    )

    items = (
        [records["departure"]]
        + records["tasks"]
        + [records["audit"]]
    )

    if len(records["tasks"]) != 8 or len(items) != 10:
        raise ValueError(
            "A departure transaction must contain "
            "one META, eight TASK, and one AUDIT record."
        )

    transact_items = []

    for item in items:
        transact_items.append(
            {
                "Put": {
                    "TableName": table_name,
                    "Item": _serialize_item(item),
                    "ConditionExpression": (
                        "attribute_not_exists(#pk) "
                        "AND attribute_not_exists(#sk)"
                    ),
                    "ExpressionAttributeNames": {
                        "#pk": "PK",
                        "#sk": "SK",
                    },
                }
            }
        )

    return transact_items


def _is_conditional_conflict(error: Exception) -> bool:
    """
    Return True only for a confirmed conditional-write failure.

    Other transaction cancellations may indicate capacity problems,
    transaction conflicts, or invalid requests. They must not all
    be reported as duplicate departures.
    """

    response = getattr(error, "response", {}) or {}
    error_code = response.get("Error", {}).get("Code")

    if error_code == "ConditionalCheckFailedException":
        return True

    if error_code != "TransactionCanceledException":
        return False

    reasons = response.get("CancellationReasons", []) or []

    return any(
        reason.get("Code") == "ConditionalCheckFailed"
        for reason in reasons
        if isinstance(reason, dict)
    )


def create_departure(
    *,
    dynamodb_client: Any,
    table_name: str,
    employee_id: str,
    employee_name: str,
    department: str,
    last_working_date: date | str,
    actor_sub: str,
    actor_role: str,
    task_definitions: list[dict[str, Any]],
    job_title: str | None = None,
    departure_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Build and atomically write one departure and its related records.

    dynamodb_client must be a low-level boto3 DynamoDB client.
    """

    records = build_departure_records(
        employee_id=employee_id,
        employee_name=employee_name,
        department=department,
        last_working_date=last_working_date,
        actor_sub=actor_sub,
        actor_role=actor_role,
        task_definitions=task_definitions,
        job_title=job_title,
        departure_id=departure_id,
        now=now,
    )

    transact_items = build_transact_items(
        table_name=table_name,
        records=records,
    )

    client_request_token = str(uuid4())

    try:
        dynamodb_client.transact_write_items(
            TransactItems=transact_items,
            ClientRequestToken=client_request_token,
            ReturnConsumedCapacity="TOTAL",
        )
    except Exception as exc:
        if _is_conditional_conflict(exc):
            raise DepartureConflictError(
                "A record with one of these keys already exists."
            ) from exc

        raise

    departure = records["departure"]

    return {
        "departureId": departure["departureId"],
        "status": departure["status"],
        "totalTasks": departure["totalTasks"],
        "openCount": departure["openCount"],
        "createdAt": departure["createdAt"],
        "taskIds": [
            item["taskId"] for item in records["tasks"]
        ],
        "auditId": records["audit"]["auditId"],
    }
