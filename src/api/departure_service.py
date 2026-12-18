
from __future__ import annotations

from decimal import Decimal
from datetime import date, datetime, timezone
import re
from typing import Any
from uuid import uuid4
import base64
import json

from .audit_service import build_audit_item
from .task_service import (
    build_task_items,
    validate_task_definitions,
)


class DepartureConflictError(Exception):
    """Raised when a departure record already exists."""

class DepartureNotFoundError(Exception):
    """Raised when a departure record does not exist."""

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

    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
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
        raise ValueError(
            "Datetime must include timezone information."
        )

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
    Build one departure META, eight TASK records, one initial AUDIT record,
    and one employee guard that prevents duplicate active departures.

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

    # Create a unique guard to prevent duplicate active departures
    # for the same employee.
    employee_guard_item = {
        "PK": f"EMP#{employee_id.upper()}",
        "SK": "ACTIVE_DEPARTURE",
        "entityType": "EMPLOYEE_GUARD",
        "employeeId": employee_id,
        "departureId": departure_id,
        "createdAt": created_at_text,
    }

    # Build the initial audit record using the shared Audit Service.
    audit_item = build_audit_item(
        departure_id=departure_id,
        action="DEPARTURE_CREATED",
        actor_sub=actor_sub,
        actor_role=actor_role,
        timestamp=created_at,
        details={
            "totalTasks": total_tasks,
            "initialOpenCount": total_tasks,
        },
    )

    return {
        "departure": departure_item,
        "tasks": task_items,
        "audit": audit_item,
        "employeeGuard": employee_guard_item,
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
    """Build eleven conditional Put operations for DynamoDB."""

    table_name = _require_text(
        table_name, "table_name", 255
    )

    items = (
        [records["departure"]]
        + records["tasks"]
        + [records["audit"]]
        + [records["employeeGuard"]]
    )

    if len(records["tasks"]) != 8 or len(items) != 11:
        raise ValueError(
            "A departure transaction must contain "
            "one META, eight TASK, one AUDIT, "
            "and one EMPLOYEE_GUARD record."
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


def _existing_departure_or_employee_guard(
    *,
    dynamodb_client: Any,
    table_name: str,
    employee_id: str,
    departure_id: str,
) -> bool:
    """Check whether a cancelled create collided with an existing key."""

    keys = (
        {
            "PK": {"S": f"EMP#{employee_id.upper()}"},
            "SK": {"S": "ACTIVE_DEPARTURE"},
        },
        {
            "PK": {"S": f"DEP#{departure_id}"},
            "SK": {"S": "META"},
        },
    )

    return any(
        bool(
            dynamodb_client.get_item(
                TableName=table_name,
                Key=key,
                ConsistentRead=True,
            ).get("Item")
        )
        for key in keys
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
    Build and atomically write one META, eight TASK records, one AUDIT,
    and one employee guard in the same transaction.

    dynamodb_client must be a low-level boto3 DynamoDB client.
    """

    table_name = _require_text(table_name, "table_name", 255)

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

        response = getattr(exc, "response", {}) or {}
        error_code = response.get("Error", {}).get("Code")
        if (
            error_code == "TransactionCanceledException"
            and _existing_departure_or_employee_guard(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                employee_id=records["departure"]["employeeId"],
                departure_id=records["departure"]["departureId"],
            )
        ):
            raise DepartureConflictError(
                "An active departure or a record with this ID already exists."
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



def _convert_decimal_values(value: Any) -> Any:
    """Convert DynamoDB Decimal values into JSON-compatible numbers."""

    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)

    if isinstance(value, dict):
        return {
            key: _convert_decimal_values(item)
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [
            _convert_decimal_values(item)
            for item in value
        ]

    return value


def _deserialize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Convert DynamoDB AttributeValue format into Python values."""

    try:
        from boto3.dynamodb.types import TypeDeserializer
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is required to read records from DynamoDB. "
            "Install it using: python -m pip install boto3"
        ) from exc

    deserializer = TypeDeserializer()

    native_item = {
        key: deserializer.deserialize(value)
        for key, value in item.items()
    }

    return _convert_decimal_values(native_item)


def get_departure(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
) -> dict[str, Any]:
    """
    Read one departure META record and its TASK records.

    Uses strongly consistent reads against the base DynamoDB table.
    Audit records are not included in this response.
    """

    table_name = _require_text(
        table_name,
        "table_name",
        255,
    )

    departure_id = _require_text(
        departure_id,
        "departure_id",
        36,
    )

    partition_key = f"DEP#{departure_id}"

    # Read the META record.
    meta_response = dynamodb_client.get_item(
        TableName=table_name,
        Key={
            "PK": {"S": partition_key},
            "SK": {"S": "META"},
        },
        ConsistentRead=True,
    )

    raw_meta = meta_response.get("Item")

    if not raw_meta:
        raise DepartureNotFoundError(
            f"Departure not found: {departure_id}"
        )

    departure = _deserialize_item(raw_meta)

    # Read TASK records only. Do not query the growing AUDIT history.
    tasks: list[dict[str, Any]] = []
    exclusive_start_key = None

    while True:
        query_params = {
            "TableName": table_name,
            "KeyConditionExpression": (
                "#pk = :pk AND begins_with(#sk, :task_prefix)"
            ),
            "ExpressionAttributeNames": {
                "#pk": "PK",
                "#sk": "SK",
            },
            "ExpressionAttributeValues": {
                ":pk": {"S": partition_key},
                ":task_prefix": {"S": "TASK#"},
            },
            "ConsistentRead": True,
        }

        if exclusive_start_key:
            query_params["ExclusiveStartKey"] = exclusive_start_key

        response = dynamodb_client.query(**query_params)

        for raw_task in response.get("Items", []):
            tasks.append(_deserialize_item(raw_task))

        exclusive_start_key = response.get("LastEvaluatedKey")

        if not exclusive_start_key:
            break

    # Return tasks in due-date order.
    tasks.sort(
        key=lambda task: (
            task.get("dueAt", ""),
            task.get("taskId", ""),
        )
    )

    return {
        "departure": departure,
        "tasks": tasks,
    }


def _encode_departure_scan_token(last_evaluated_key: dict[str, Any]) -> str:
    """Encode a DynamoDB pagination key for API clients."""

    raw = json.dumps(
        last_evaluated_key,
        separators=(",", ":"),
    ).encode("utf-8")

    return (
        base64.urlsafe_b64encode(raw)
        .decode("ascii")
        .rstrip("=")
    )


def _decode_departure_scan_token(token: str | None) -> dict[str, Any] | None:
    """Decode and validate a DynamoDB pagination token."""

    if token is None or token == "":
        return None

    if not isinstance(token, str) or len(token) > 4096:
        raise ValueError("Invalid pagination token.")

    try:
        padding = "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(token + padding)
        key = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid pagination token.") from exc

    if not isinstance(key, dict) or set(key) != {"PK", "SK"}:
        raise ValueError("Invalid pagination token.")

    for attribute in ("PK", "SK"):
        value = key.get(attribute)

        if (
            not isinstance(value, dict)
            or set(value) != {"S"}
            or not isinstance(value["S"], str)
            or not value["S"]
        ):
            raise ValueError("Invalid pagination token.")

    return key


def list_departures(
    *,
    dynamodb_client: Any,
    table_name: str,
    page_size: int = 100,
    next_token: str | None = None,
) -> dict[str, Any]:
    """
    List Departure META records using a filtered, paginated table scan.

    This is suitable for the current small demo dataset.
    HR-only authorization is enforced by the API handler.
    """

    table_name = _require_text(
        table_name,
        "table_name",
        255,
    )

    if (
        isinstance(page_size, bool)
        or not isinstance(page_size, int)
        or not 1 <= page_size <= 100
    ):
        raise ValueError("page_size must be between 1 and 100.")

    exclusive_start_key = _decode_departure_scan_token(next_token)

    scan_params = {
        "TableName": table_name,
        "Limit": page_size,
        "FilterExpression": (
            "#entity_type = :departure_type AND #sk = :meta"
        ),
        "ProjectionExpression": (
            "#departure_id, #employee_id, #employee_name, "
            "#department, #job_title, #last_working_date, "
            "#status, #total_tasks, #open_count, "
            "#created_at, #updated_at"
        ),
        "ExpressionAttributeNames": {
            "#entity_type": "entityType",
            "#sk": "SK",
            "#departure_id": "departureId",
            "#employee_id": "employeeId",
            "#employee_name": "employeeName",
            "#department": "department",
            "#job_title": "jobTitle",
            "#last_working_date": "lastWorkingDate",
            "#status": "status",
            "#total_tasks": "totalTasks",
            "#open_count": "openCount",
            "#created_at": "createdAt",
            "#updated_at": "updatedAt",
        },
        "ExpressionAttributeValues": {
            ":departure_type": {"S": "DEPARTURE"},
            ":meta": {"S": "META"},
        },
    }

    if exclusive_start_key:
        scan_params["ExclusiveStartKey"] = exclusive_start_key

    response = dynamodb_client.scan(**scan_params)

    items = [
        _deserialize_item(item)
        for item in response.get("Items", [])
    ]

    last_evaluated_key = response.get("LastEvaluatedKey")
    encoded_next_token = (
        _encode_departure_scan_token(last_evaluated_key)
        if last_evaluated_key
        else None
    )

    return {
        "items": items,
        "count": len(items),
        "nextToken": encoded_next_token,
        "hasMore": encoded_next_token is not None,
    }

