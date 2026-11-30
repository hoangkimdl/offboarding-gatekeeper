
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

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
