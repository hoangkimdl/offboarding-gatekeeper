
from __future__ import annotations

from uuid import uuid4
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from .audit_service import build_audit_item

VN_TZ = timezone(timedelta(hours=7))
UTC = timezone.utc

ALLOWED_ROLES = {"hr", "it", "finance"}

REQUIRED_FIELDS = {
    "taskId",
    "title",
    "description",
    "ownerRole",
    "dueOffsetDays",
}

class TaskNotFoundError(Exception):
    """Raised when a task does not exist."""


class TaskForbiddenError(Exception):
    """Raised when the actor cannot complete this task."""


class TaskConflictError(Exception):
    """Raised when the task cannot be completed in its current state."""

def _authorize_task_owner(
    *,
    owner_role: str,
    actor_roles: set[str] | frozenset[str] | list[str] | tuple[str, ...],
) -> str:
    """Ensure that the actor belongs to the task's owner role."""

    if not isinstance(owner_role, str):
        raise ValueError("owner_role must be a string.")

    owner_role = owner_role.strip().lower()

    if owner_role not in ALLOWED_ROLES:
        raise ValueError("Task has an invalid ownerRole.")

    if isinstance(actor_roles, str):
        actor_roles = {actor_roles}

    if not isinstance(actor_roles, (set, frozenset, list, tuple)):
        raise ValueError("actor_roles must be a collection of roles.")

    normalized_roles = {
        role.strip().lower()
        for role in actor_roles
        if isinstance(role, str) and role.strip()
    }

    if owner_role not in normalized_roles:
        raise TaskForbiddenError(
            "You are not authorized to complete this task."
        )

    return owner_role


def validate_task_definitions(
    tasks: list[dict[str, Any]],
) -> None:
    """Validate the task definitions loaded from the checklist."""

    if not isinstance(tasks, list) or len(tasks) != 8:
        raise ValueError("The checklist must contain exactly 8 tasks.")

    seen_ids: set[str] = set()

    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            raise ValueError(f"Task at index {index} must be an object.")

        missing_fields = REQUIRED_FIELDS - task.keys()
        if missing_fields:
            raise ValueError(
                f"Task at index {index} is missing: "
                f"{', '.join(sorted(missing_fields))}"
            )

        task_id = task["taskId"]

        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError(f"Task at index {index} has an invalid taskId.")

        if task_id in seen_ids:
            raise ValueError(f"Duplicate taskId: {task_id}")

        seen_ids.add(task_id)

        for field in ("title", "description"):
            if not isinstance(task[field], str) or not task[field].strip():
                raise ValueError(f"Task {task_id} has an invalid {field}.")

        if task["ownerRole"] not in ALLOWED_ROLES:
            raise ValueError(f"Task {task_id} has an invalid ownerRole.")

        offset = task["dueOffsetDays"]
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError(
                f"Task {task_id} must have an integer dueOffsetDays."
            )


def load_checklist(path: str | Path) -> list[dict[str, Any]]:
    """Load and validate the offboarding checklist JSON file."""

    checklist_path = Path(path)

    with checklist_path.open("r", encoding="utf-8") as file:
        payload = json.load(file)

    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("Unsupported or invalid checklist version.")

    tasks = payload.get("tasks")
    validate_task_definitions(tasks)

    return tasks


def _to_utc_string(value: datetime) -> str:
    """Convert an aware datetime to an ISO 8601 UTC string."""

    return (
        value.astimezone(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def build_task_items(
    *,
    departure_id: str,
    last_working_date: date | str,
    created_at: datetime,
    task_definitions: list[dict[str, Any]],
) -> list[dict[str, Any]]:

    if not isinstance(departure_id, str) or not departure_id.strip():
        raise ValueError("departure_id must not be empty.")

    if isinstance(last_working_date, str):
        try:
            last_working_date = date.fromisoformat(last_working_date)
        except ValueError as exc:
            raise ValueError(
                "last_working_date must use YYYY-MM-DD format."
            ) from exc

    if (
        not isinstance(last_working_date, date)
        or isinstance(last_working_date, datetime)
    ):
        raise ValueError("last_working_date must be a date.")

    if (
        not isinstance(created_at, datetime)
        or created_at.tzinfo is None
        or created_at.utcoffset() is None
    ):
        raise ValueError("created_at must be a timezone-aware datetime.")

    validate_task_definitions(task_definitions)

    created_at_text = _to_utc_string(created_at)
    items: list[dict[str, Any]] = []

    for definition in task_definitions:
        task_id = definition["taskId"]

        due_date = last_working_date + timedelta(
            days=definition["dueOffsetDays"]
        )

        due_local = datetime.combine(
            due_date,
            time(hour=8, minute=0),
            tzinfo=VN_TZ,
        )

        due_at = _to_utc_string(due_local)

        item = {
            "PK": f"DEP#{departure_id}",
            "SK": f"TASK#{task_id}",
            "entityType": "TASK",
            "departureId": departure_id,
            "taskId": task_id,
            "title": definition["title"],
            "description": definition["description"],
            "ownerRole": definition["ownerRole"],
            "status": "OPEN",
            "dueDate": due_date.isoformat(),
            "dueOffsetDays": definition["dueOffsetDays"],
            "dueAt": due_at,
            "createdAt": created_at_text,
            "updatedAt": created_at_text,
            "lastNotifiedLevel": -1,
            "gsi1pk": "OPEN",
            "gsi1sk": f"{due_at}#{departure_id}#{task_id}",
        }

        items.append(item)

    return items

def get_task_for_completion(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
) -> dict[str, Any]:
    """Read a task consistently before attempting completion."""

    for value, field_name in (
        (table_name, "table_name"),
        (departure_id, "departure_id"),
        (task_id, "task_id"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must not be empty.")

    try:
        from boto3.dynamodb.types import TypeDeserializer
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is required to read tasks from DynamoDB."
        ) from exc

    response = dynamodb_client.get_item(
        TableName=table_name.strip(),
        Key={
            "PK": {"S": f"DEP#{departure_id.strip()}"},
            "SK": {"S": f"TASK#{task_id.strip()}"},
        },
        ConsistentRead=True,
    )

    raw_item = response.get("Item")

    if not raw_item:
        raise TaskNotFoundError(
            f"Task not found: {task_id}"
        )

    deserializer = TypeDeserializer()

    task = {
        key: deserializer.deserialize(value)
        for key, value in raw_item.items()
    }

    if task.get("status") != "OPEN":
        raise TaskConflictError(
            "Only OPEN tasks can be completed."
        )

    return task

def _serialize_dynamodb_item(
    item: dict[str, Any],
) -> dict[str, Any]:
    """Convert a Python dictionary to DynamoDB AttributeValue format."""

    try:
        from boto3.dynamodb.types import TypeSerializer
    except ImportError as exc:
        raise RuntimeError(
            "boto3 is required to write records to DynamoDB."
        ) from exc

    serializer = TypeSerializer()

    return {
        key: serializer.serialize(value)
        for key, value in item.items()
    }

def complete_task(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
    actor_sub: str,
    actor_roles: set[str] | frozenset[str] | list[str] | tuple[str, ...],
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Complete one OPEN task using an atomic DynamoDB transaction.

    The transaction:
    1. Updates the TASK record.
    2. Decrements META.openCount.
    3. Creates an append-only AUDIT record.
    """

    for value, field_name in (
        (table_name, "table_name"),
        (departure_id, "departure_id"),
        (task_id, "task_id"),
        (actor_sub, "actor_sub"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must not be empty.")

    table_name = table_name.strip()
    departure_id = departure_id.strip()
    task_id = task_id.strip()
    actor_sub = actor_sub.strip()

    if len(table_name) > 255:
        raise ValueError("table_name is too long.")

    if len(departure_id) > 36:
        raise ValueError("departure_id is too long.")

    if len(task_id) > 64:
        raise ValueError("task_id is too long.")

    if len(actor_sub) > 128:
        raise ValueError("actor_sub is too long.")

    completed_at = now or datetime.now(timezone.utc)

    if (
        not isinstance(completed_at, datetime)
        or completed_at.tzinfo is None
        or completed_at.utcoffset() is None
    ):
        raise ValueError(
            "now must be a timezone-aware datetime."
        )

    # Read the task and verify that it is still OPEN.
    task = get_task_for_completion(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        departure_id=departure_id,
        task_id=task_id,
    )

    # Only the task's owner role can complete it.
    actor_role = _authorize_task_owner(
        owner_role=task["ownerRole"],
        actor_roles=actor_roles,
    )

    completed_at_text = _to_utc_string(completed_at)

    # Build an append-only audit record.
    audit_item = build_audit_item(
        departure_id=departure_id,
        action="TASK_COMPLETED",
        actor_sub=actor_sub,
        actor_role=actor_role,
        timestamp=completed_at,
        details={
            "taskId": task_id,
            "previousStatus": "OPEN",
            "newStatus": "DONE",
        },
    )

    partition_key = f"DEP#{departure_id}"

    transact_items = [
        {
            "Update": {
                "TableName": table_name,
                "Key": {
                    "PK": {"S": partition_key},
                    "SK": {"S": f"TASK#{task_id}"},
                },
                "UpdateExpression": (
                    "SET #status = :done, "
                    "#updatedAt = :completed_at, "
                    "#completedAt = :completed_at, "
                    "#completedBySub = :actor_sub, "
                    "#completedByRole = :actor_role "
                    "REMOVE #gsi1pk, #gsi1sk"
                ),
                "ConditionExpression": (
                    "#status = :open "
                    "AND #ownerRole = :owner_role"
                ),
                "ExpressionAttributeNames": {
                    "#status": "status",
                    "#updatedAt": "updatedAt",
                    "#completedAt": "completedAt",
                    "#completedBySub": "completedBySub",
                    "#completedByRole": "completedByRole",
                    "#ownerRole": "ownerRole",
                    "#gsi1pk": "gsi1pk",
                    "#gsi1sk": "gsi1sk",
                },
                "ExpressionAttributeValues": {
                    ":open": {"S": "OPEN"},
                    ":done": {"S": "DONE"},
                    ":completed_at": {"S": completed_at_text},
                    ":actor_sub": {"S": actor_sub},
                    ":actor_role": {"S": actor_role},
                    ":owner_role": {"S": actor_role},
                },
            }
        },
        {
            "Update": {
                "TableName": table_name,
                "Key": {
                    "PK": {"S": partition_key},
                    "SK": {"S": "META"},
                },
                "UpdateExpression": (
                    "SET #updatedAt = :completed_at "
                    "ADD #openCount :decrement"
                ),
                "ConditionExpression": (
                    "attribute_exists(#pk) "
                    "AND #openCount > :zero"
                ),
                "ExpressionAttributeNames": {
                    "#pk": "PK",
                    "#openCount": "openCount",
                    "#updatedAt": "updatedAt",
                },
                "ExpressionAttributeValues": {
                    ":completed_at": {"S": completed_at_text},
                    ":decrement": {"N": "-1"},
                    ":zero": {"N": "0"},
                },
            }
        },
        {
            "Put": {
                "TableName": table_name,
                "Item": _serialize_dynamodb_item(audit_item),
                "ConditionExpression": (
                    "attribute_not_exists(#pk) "
                    "AND attribute_not_exists(#sk)"
                ),
                "ExpressionAttributeNames": {
                    "#pk": "PK",
                    "#sk": "SK",
                },
            }
        },
    ]

    try:
        dynamodb_client.transact_write_items(
            TransactItems=transact_items,
            ClientRequestToken=str(uuid4()),
            ReturnConsumedCapacity="TOTAL",
        )

    except Exception as exc:
        response = getattr(exc, "response", {}) or {}
        error_code = response.get("Error", {}).get("Code")

        if error_code == "TransactionCanceledException":
            reasons = response.get("CancellationReasons", []) or []

            # Operation 0: task update.
            if (
                len(reasons) > 0
                and reasons[0].get("Code") == "ConditionalCheckFailed"
            ):
                raise TaskConflictError(
                    "The task was changed by another request "
                    "or is no longer OPEN."
                ) from exc

            # Operation 1: META update.
            if (
                len(reasons) > 1
                and reasons[1].get("Code") == "ConditionalCheckFailed"
            ):
                raise TaskConflictError(
                    "The departure record is missing "
                    "or has no remaining open tasks."
                ) from exc

        raise

    return {
        "departureId": departure_id,
        "taskId": task_id,
        "status": "DONE",
        "completedAt": completed_at_text,
        "completedBySub": actor_sub,
        "completedByRole": actor_role,
        "auditId": audit_item["auditId"],
    }

def waive_task(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
    actor_sub: str,
    actor_roles: set[str] | frozenset[str] | list[str] | tuple[str, ...],
    reason: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """
    Waive one OPEN task by HR using an atomic DynamoDB transaction.

    The transaction:
    1. Updates the TASK record to WAIVED.
    2. Decrements META.openCount.
    3. Creates an append-only AUDIT record.

    Only HR can waive a task, and a reason is mandatory.
    """

    for value, field_name in (
        (table_name, "table_name"),
        (departure_id, "departure_id"),
        (task_id, "task_id"),
        (actor_sub, "actor_sub"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must not be empty.")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("reason must not be empty.")

    table_name = table_name.strip()
    departure_id = departure_id.strip()
    task_id = task_id.strip()
    actor_sub = actor_sub.strip()
    reason = reason.strip()

    if len(table_name) > 255:
        raise ValueError("table_name is too long.")

    if len(departure_id) > 36:
        raise ValueError("departure_id is too long.")

    if len(task_id) > 64:
        raise ValueError("task_id is too long.")

    if len(actor_sub) > 128:
        raise ValueError("actor_sub is too long.")

    if len(reason) > 500:
        raise ValueError("reason must not exceed 500 characters.")

    # Normalize actor roles and enforce HR-only authorization.
    if isinstance(actor_roles, str):
        role_values = [actor_roles]
    elif isinstance(actor_roles, (set, frozenset, list, tuple)):
        role_values = actor_roles
    else:
        raise ValueError("actor_roles must be a collection of role names.")

    normalized_roles = {
        role.strip().lower()
        for role in role_values
        if isinstance(role, str) and role.strip()
    }

    if "hr" not in normalized_roles:
        raise TaskForbiddenError(
            "Only HR users can waive tasks."
        )

    waived_at = now or datetime.now(timezone.utc)

    if (
        not isinstance(waived_at, datetime)
        or waived_at.tzinfo is None
        or waived_at.utcoffset() is None
    ):
        raise ValueError(
            "now must be a timezone-aware datetime."
        )

    # Read the task and verify that it is still OPEN.
    try:
        get_task_for_completion(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            departure_id=departure_id,
            task_id=task_id,
        )
    except TaskConflictError as exc:
        raise TaskConflictError(
            "Only OPEN tasks can be waived."
        ) from exc

    waived_at_text = _to_utc_string(waived_at)

    # Build an append-only audit record.
    audit_item = build_audit_item(
        departure_id=departure_id,
        action="TASK_WAIVED",
        actor_sub=actor_sub,
        actor_role="hr",
        timestamp=waived_at,
        details={
            "taskId": task_id,
            "previousStatus": "OPEN",
            "newStatus": "WAIVED",
            "reason": reason,
        },
    )

    partition_key = f"DEP#{departure_id}"

    transact_items = [
        {
            "Update": {
                "TableName": table_name,
                "Key": {
                    "PK": {"S": partition_key},
                    "SK": {"S": f"TASK#{task_id}"},
                },
                "UpdateExpression": (
                    "SET #status = :waived, "
                    "#updatedAt = :waived_at, "
                    "#waivedAt = :waived_at, "
                    "#waivedBySub = :actor_sub, "
                    "#waivedByRole = :actor_role, "
                    "#waiverReason = :reason "
                    "REMOVE #gsi1pk, #gsi1sk"
                ),
                "ConditionExpression": "#status = :open",
                "ExpressionAttributeNames": {
                    "#status": "status",
                    "#updatedAt": "updatedAt",
                    "#waivedAt": "waivedAt",
                    "#waivedBySub": "waivedBySub",
                    "#waivedByRole": "waivedByRole",
                    "#waiverReason": "waiverReason",
                    "#gsi1pk": "gsi1pk",
                    "#gsi1sk": "gsi1sk",
                },
                "ExpressionAttributeValues": {
                    ":open": {"S": "OPEN"},
                    ":waived": {"S": "WAIVED"},
                    ":waived_at": {"S": waived_at_text},
                    ":actor_sub": {"S": actor_sub},
                    ":actor_role": {"S": "hr"},
                    ":reason": {"S": reason},
                },
            }
        },
        {
            "Update": {
                "TableName": table_name,
                "Key": {
                    "PK": {"S": partition_key},
                    "SK": {"S": "META"},
                },
                "UpdateExpression": (
                    "SET #updatedAt = :waived_at "
                    "ADD #openCount :decrement"
                ),
                "ConditionExpression": (
                    "attribute_exists(#pk) "
                    "AND #openCount > :zero"
                ),
                "ExpressionAttributeNames": {
                    "#pk": "PK",
                    "#openCount": "openCount",
                    "#updatedAt": "updatedAt",
                },
                "ExpressionAttributeValues": {
                    ":waived_at": {"S": waived_at_text},
                    ":decrement": {"N": "-1"},
                    ":zero": {"N": "0"},
                },
            }
        },
        {
            "Put": {
                "TableName": table_name,
                "Item": _serialize_dynamodb_item(audit_item),
                "ConditionExpression": (
                    "attribute_not_exists(#pk) "
                    "AND attribute_not_exists(#sk)"
                ),
                "ExpressionAttributeNames": {
                    "#pk": "PK",
                    "#sk": "SK",
                },
            }
        },
    ]

    try:
        dynamodb_client.transact_write_items(
            TransactItems=transact_items,
            ClientRequestToken=str(uuid4()),
            ReturnConsumedCapacity="TOTAL",
        )

    except Exception as exc:
        response = getattr(exc, "response", {}) or {}
        error_code = response.get("Error", {}).get("Code")

        if error_code == "TransactionCanceledException":
            reasons = response.get("CancellationReasons", []) or []

            # Operation 0: task update.
            if (
                len(reasons) > 0
                and reasons[0].get("Code") == "ConditionalCheckFailed"
            ):
                raise TaskConflictError(
                    "The task was changed by another request "
                    "or is no longer OPEN."
                ) from exc

            # Operation 1: META update.
            if (
                len(reasons) > 1
                and reasons[1].get("Code") == "ConditionalCheckFailed"
            ):
                raise TaskConflictError(
                    "The departure record is missing "
                    "or has no remaining open tasks."
                ) from exc

        raise

    return {
        "departureId": departure_id,
        "taskId": task_id,
        "status": "WAIVED",
        "waivedAt": waived_at_text,
        "waivedBySub": actor_sub,
        "waivedByRole": "hr",
        "waiverReason": reason,
        "auditId": audit_item["auditId"],
    }