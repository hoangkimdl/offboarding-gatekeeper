"""Scheduled reminder and escalation worker for Offboarding Gatekeeper.

The worker queries the existing OpenTasksDueIndex, claims each reminder level
with a conditional DynamoDB update, publishes through one SNS topic, then
records the successful notification and an audit event atomically.

Delivery is at-least-once across SNS and DynamoDB: those two services cannot
participate in one transaction. Conditional claims prevent concurrent workers
from normally publishing the same level at the same time. A rare crash after
SNS accepts a message but before DynamoDB finalization can still cause a retry
and a duplicate email after the claim lease expires.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

import boto3
from boto3.dynamodb.types import TypeSerializer

from src.api.audit_service import build_audit_item

LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)

UTC = timezone.utc
VIETNAM_TZ = timezone(timedelta(hours=7))
ALLOWED_OWNER_ROLES = {"hr", "it", "finance"}
INDEX_NAME = "OpenTasksDueIndex"
QUERY_PAGE_SIZE = 100
CLAIM_LEASE_SECONDS = 600
MAX_NOTIFICATION_LEVEL = 3

LEVEL_NAMES = {
    0: "UPCOMING_DEADLINE",
    1: "TASK_DUE",
    2: "OVERDUE_24_HOURS",
    3: "ESCALATION_72_HOURS",
}

LEVEL_MESSAGES = {
    0: "This task is due within the next 24 hours.",
    1: "This task has reached its due time and remains open.",
    2: "This task is more than 24 hours overdue.",
    3: "This task is more than 72 hours overdue. Escalation is required.",
}


def _as_utc(value: datetime, field_name: str = "now") -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(f"{field_name} must be a timezone-aware datetime.")
    return value.astimezone(UTC)


def _format_utc(value: datetime) -> str:
    return (
        _as_utc(value)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _parse_datetime(value: Any, field_name: str = "dueAt") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty ISO 8601 string.")

    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO 8601 datetime.") from exc

    return _as_utc(parsed, field_name)


def determine_notification_level(
    due_at: str | datetime,
    now: datetime,
) -> int | None:
    """Return the highest currently applicable reminder level, or None.

    Level 0: from 24 hours before the due time until the due time.
    Level 1: due time through less than 24 hours overdue.
    Level 2: from 24 hours through less than 72 hours overdue.
    Level 3: 72 hours overdue and later.

    If the worker missed an earlier window, only the highest applicable level
    is returned; it will not send a burst of old reminder levels.
    """
    current = _as_utc(now)
    due = _parse_datetime(due_at) if isinstance(due_at, str) else _as_utc(due_at, "due_at")
    remaining = due - current

    if remaining > timedelta(hours=24):
        return None
    if remaining > timedelta(0):
        return 0
    if remaining > -timedelta(hours=24):
        return 1
    if remaining > -timedelta(hours=72):
        return 2
    return 3


def _string_value(item: dict[str, Any], name: str, default: str | None = None) -> str | None:
    attribute = item.get(name)
    if not isinstance(attribute, dict):
        return default
    value = attribute.get("S")
    return value if isinstance(value, str) else default


def _number_value(item: dict[str, Any], name: str, default: int | None = None) -> int | None:
    attribute = item.get(name)
    if not isinstance(attribute, dict):
        return default

    raw = attribute.get("N")
    if not isinstance(raw, str):
        return default

    try:
        number = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"DynamoDB attribute {name} is not a valid number.") from exc

    if number != number.to_integral_value():
        raise ValueError(f"DynamoDB attribute {name} must be an integer.")
    return int(number)


def _extract_task(item: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ValueError("A queried task must be a DynamoDB item.")

    task = {
        "departureId": _string_value(item, "departureId"),
        "taskId": _string_value(item, "taskId"),
        "title": _string_value(item, "title"),
        "description": _string_value(item, "description", ""),
        "ownerRole": _string_value(item, "ownerRole"),
        "status": _string_value(item, "status"),
        "dueAt": _string_value(item, "dueAt"),
        "lastNotifiedLevel": _number_value(item, "lastNotifiedLevel", -1),
    }

    for field in ("departureId", "taskId", "title", "ownerRole", "status", "dueAt"):
        value = task[field]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Task is missing a valid {field}.")

    task["ownerRole"] = task["ownerRole"].strip().lower()
    if task["ownerRole"] not in ALLOWED_OWNER_ROLES:
        raise ValueError("Task has an unsupported ownerRole.")
    if task["lastNotifiedLevel"] is None:
        task["lastNotifiedLevel"] = -1

    return task


def _get_departure_meta(
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
) -> dict[str, Any] | None:
    response = dynamodb_client.get_item(
        TableName=table_name,
        Key={
            "PK": {"S": f"DEP#{departure_id}"},
            "SK": {"S": "META"},
        },
        ConsistentRead=True,
    )
    return response.get("Item") or None


def _get_task_item(
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
) -> dict[str, Any] | None:
    """Read the authoritative task record consistently after claiming it."""
    response = dynamodb_client.get_item(
        TableName=table_name,
        Key={
            "PK": {"S": f"DEP#{departure_id}"},
            "SK": {"S": f"TASK#{task_id}"},
        },
        ConsistentRead=True,
    )
    return response.get("Item") or None


def _is_conditional_failure(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error", {})
    return isinstance(error, dict) and error.get("Code") == "ConditionalCheckFailedException"


def _is_transaction_condition_failure(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False

    error = response.get("Error", {})
    if not isinstance(error, dict) or error.get("Code") != "TransactionCanceledException":
        return False

    reasons = response.get("CancellationReasons") or []
    return any(
        isinstance(reason, dict) and reason.get("Code") == "ConditionalCheckFailed"
        for reason in reasons
    )


def _claim_notification(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
    level: int,
    now: datetime,
    claim_token: str,
    lease_seconds: int = CLAIM_LEASE_SECONDS,
) -> bool:
    now_utc = _as_utc(now)
    now_text = _format_utc(now_utc)
    lease_until = _format_utc(now_utc + timedelta(seconds=lease_seconds))

    try:
        dynamodb_client.update_item(
            TableName=table_name,
            Key={
                "PK": {"S": f"DEP#{departure_id}"},
                "SK": {"S": f"TASK#{task_id}"},
            },
            UpdateExpression=(
                "SET #claimToken = :claim_token, "
                "#claimLevel = :claim_level, "
                "#claimUntil = :claim_until"
            ),
            ConditionExpression=(
                "#status = :open "
                "AND (attribute_not_exists(#lastLevel) OR #lastLevel < :claim_level) "
                "AND (attribute_not_exists(#claimUntil) OR #claimUntil <= :now)"
            ),
            ExpressionAttributeNames={
                "#status": "status",
                "#lastLevel": "lastNotifiedLevel",
                "#claimToken": "notificationClaimToken",
                "#claimLevel": "notificationClaimLevel",
                "#claimUntil": "notificationClaimUntil",
            },
            ExpressionAttributeValues={
                ":open": {"S": "OPEN"},
                ":claim_level": {"N": str(level)},
                ":claim_token": {"S": claim_token},
                ":claim_until": {"S": lease_until},
                ":now": {"S": now_text},
            },
        )
        return True
    except Exception as exc:
        if _is_conditional_failure(exc):
            return False
        raise


def _release_claim(
    *,
    dynamodb_client: Any,
    table_name: str,
    departure_id: str,
    task_id: str,
    claim_token: str,
) -> None:
    try:
        dynamodb_client.update_item(
            TableName=table_name,
            Key={
                "PK": {"S": f"DEP#{departure_id}"},
                "SK": {"S": f"TASK#{task_id}"},
            },
            UpdateExpression=(
                "REMOVE #claimToken, #claimLevel, #claimUntil"
            ),
            ConditionExpression="#claimToken = :claim_token",
            ExpressionAttributeNames={
                "#claimToken": "notificationClaimToken",
                "#claimLevel": "notificationClaimLevel",
                "#claimUntil": "notificationClaimUntil",
            },
            ExpressionAttributeValues={
                ":claim_token": {"S": claim_token},
            },
        )
    except Exception as exc:
        if not _is_conditional_failure(exc):
            LOGGER.exception("Could not release notification claim for %s/%s", departure_id, task_id)


def _build_email(
    *,
    task: dict[str, Any],
    meta_item: dict[str, Any],
    level: int,
) -> tuple[str, str]:
    due_utc = _parse_datetime(task["dueAt"])
    due_local = due_utc.astimezone(VIETNAM_TZ)

    employee_name = _string_value(meta_item, "employeeName", "Not provided")
    employee_id = _string_value(meta_item, "employeeId", "Not provided")
    department = _string_value(meta_item, "department", "Not provided")
    last_working_date = _string_value(meta_item, "lastWorkingDate", "Not provided")

    level_name = LEVEL_NAMES[level]
    subject = f"[Offboarding Gatekeeper] {level_name}: {task['title']}"
    subject = subject[:100]

    lines = [
        "Offboarding Gatekeeper automated task notification",
        "",
        f"Notification level: {level} - {level_name}",
        f"Status: {LEVEL_MESSAGES[level]}",
        "",
        f"Employee: {employee_name}",
        f"Employee ID: {employee_id}",
        f"Department: {department}",
        f"Last working date: {last_working_date}",
        "",
        f"Task: {task['title']}",
        f"Responsible team: {task['ownerRole'].upper()}",
        f"Task ID: {task['taskId']}",
        f"Due time: {due_local.strftime('%Y-%m-%d %H:%M')} (UTC+07:00)",
        f"Departure ID: {task['departureId']}",
        "",
        "Please sign in to Offboarding Gatekeeper and review this task.",
        "This is an automated notification. Please do not reply to this email.",
    ]
    return subject, "\n".join(lines)


def _finalize_notification(
    *,
    dynamodb_client: Any,
    table_name: str,
    task: dict[str, Any],
    level: int,
    now: datetime,
    claim_token: str,
    sns_message_id: str,
) -> None:
    now_utc = _as_utc(now)
    now_text = _format_utc(now_utc)

    audit_item = build_audit_item(
        departure_id=task["departureId"],
        action="TASK_REMINDER_SENT",
        actor_sub="SYSTEM",
        actor_role="system",
        timestamp=now_utc,
        details={
            "taskId": task["taskId"],
            "ownerRole": task["ownerRole"],
            "notificationLevel": level,
            "notificationName": LEVEL_NAMES[level],
            "dueAt": task["dueAt"],
            "snsMessageId": sns_message_id,
        },
    )

    serializer = TypeSerializer()
    serialized_audit = {
        name: serializer.serialize(value)
        for name, value in audit_item.items()
    }

    dynamodb_client.transact_write_items(
        TransactItems=[
            {
                "Update": {
                    "TableName": table_name,
                    "Key": {
                        "PK": {"S": f"DEP#{task['departureId']}"},
                        "SK": {"S": f"TASK#{task['taskId']}"},
                    },
                    "UpdateExpression": (
                        "SET #lastLevel = :level, "
                        "#lastAt = :notified_at, "
                        "#lastMessageId = :message_id "
                        "REMOVE #claimToken, #claimLevel, #claimUntil"
                    ),
                    "ConditionExpression": (
                        "#status = :open AND #claimToken = :claim_token "
                        "AND (attribute_not_exists(#lastLevel) OR #lastLevel < :level)"
                    ),
                    "ExpressionAttributeNames": {
                        "#status": "status",
                        "#lastLevel": "lastNotifiedLevel",
                        "#lastAt": "lastNotifiedAt",
                        "#lastMessageId": "lastNotificationMessageId",
                        "#claimToken": "notificationClaimToken",
                        "#claimLevel": "notificationClaimLevel",
                        "#claimUntil": "notificationClaimUntil",
                    },
                    "ExpressionAttributeValues": {
                        ":open": {"S": "OPEN"},
                        ":claim_token": {"S": claim_token},
                        ":level": {"N": str(level)},
                        ":notified_at": {"S": now_text},
                        ":message_id": {"S": sns_message_id},
                    },
                }
            },
            {
                "Put": {
                    "TableName": table_name,
                    "Item": serialized_audit,
                    "ConditionExpression": (
                        "attribute_not_exists(#pk) AND attribute_not_exists(#sk)"
                    ),
                    "ExpressionAttributeNames": {
                        "#pk": "PK",
                        "#sk": "SK",
                    },
                }
            },
        ],
        ClientRequestToken=uuid4().hex,
    )


def _process_candidate(
    *,
    dynamodb_client: Any,
    sns_client: Any,
    table_name: str,
    topic_arn: str,
    task: dict[str, Any],
    level: int,
    now: datetime,
) -> str:
    claim_token = uuid4().hex
    claimed = _claim_notification(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        departure_id=task["departureId"],
        task_id=task["taskId"],
        level=level,
        now=now,
        claim_token=claim_token,
    )
    if not claimed:
        return "claim_not_acquired"

    try:
        # GSI results are eventually consistent. Re-read the base-table item
        # strongly after obtaining the claim so a task completed between Query
        # and claim processing is not notified based on a stale GSI result.
        raw_task = _get_task_item(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            departure_id=task["departureId"],
            task_id=task["taskId"],
        )
        if not raw_task:
            _release_claim(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                departure_id=task["departureId"],
                task_id=task["taskId"],
                claim_token=claim_token,
            )
            return "task_missing"

        current_status = _string_value(raw_task, "status")
        current_claim_token = _string_value(raw_task, "notificationClaimToken")
        if current_claim_token != claim_token:
            # The claim no longer belongs to this invocation. Never clear a
            # different worker's claim.
            return "claim_lost"

        if current_status != "OPEN":
            _release_claim(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                departure_id=task["departureId"],
                task_id=task["taskId"],
                claim_token=claim_token,
            )
            return "task_no_longer_open"

        current_task = _extract_task(raw_task)
        if current_task["lastNotifiedLevel"] >= level:
            _release_claim(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                departure_id=task["departureId"],
                task_id=task["taskId"],
                claim_token=claim_token,
            )
            return "already_notified"

        # Use the current strongly-read task data in the email and audit.
        task = current_task
        meta_item = _get_departure_meta(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            departure_id=task["departureId"],
        )
        if not meta_item:
            _release_claim(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                departure_id=task["departureId"],
                task_id=task["taskId"],
                claim_token=claim_token,
            )
            LOGGER.warning("META item not found for departure %s", task["departureId"])
            return "departure_meta_missing"

        meta_status = _string_value(meta_item, "status")
        if meta_status != "OPEN":
            _release_claim(
                dynamodb_client=dynamodb_client,
                table_name=table_name,
                departure_id=task["departureId"],
                task_id=task["taskId"],
                claim_token=claim_token,
            )
            return "departure_not_open"

        subject, message = _build_email(task=task, meta_item=meta_item, level=level)
    except Exception:
        _release_claim(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            departure_id=task["departureId"],
            task_id=task["taskId"],
            claim_token=claim_token,
        )
        raise

    try:
        publish_response = sns_client.publish(
            TopicArn=topic_arn,
            Subject=subject,
            Message=message,
        )
    except Exception:
        _release_claim(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            departure_id=task["departureId"],
            task_id=task["taskId"],
            claim_token=claim_token,
        )
        raise

    message_id = publish_response.get("MessageId")
    if not isinstance(message_id, str) or not message_id.strip():
        # SNS should always return MessageId after accepting Publish. Keep the
        # claim until its lease expires rather than immediately risking resend.
        raise RuntimeError("SNS Publish returned no MessageId; claim left to expire safely.")

    try:
        _finalize_notification(
            dynamodb_client=dynamodb_client,
            table_name=table_name,
            task=task,
            level=level,
            now=now,
            claim_token=claim_token,
            sns_message_id=message_id,
        )
    except Exception as exc:
        if _is_transaction_condition_failure(exc):
            # SNS accepted the message, but task state or claim ownership changed.
            # Keep the lease rather than risk an immediate duplicate.
            LOGGER.warning(
                "SNS accepted notification for %s/%s, but task state changed before finalization",
                task["departureId"],
                task["taskId"],
            )
            return "sent_but_not_finalized"
        # Do not release a successful SNS publish claim here. It will expire;
        # this avoids an immediate duplicate if finalization had an ambiguous result.
        raise

    return "published"


def run_sweeper(
    *,
    dynamodb_client: Any,
    sns_client: Any,
    table_name: str,
    topic_arn: str,
    now: datetime | None = None,
    index_name: str = INDEX_NAME,
    page_size: int = QUERY_PAGE_SIZE,
) -> dict[str, int | str]:
    """Run one complete sweep and return counters suitable for CloudWatch logs."""
    if not isinstance(table_name, str) or not table_name.strip():
        raise ValueError("table_name must not be empty.")
    if not isinstance(topic_arn, str) or not topic_arn.strip():
        raise ValueError("topic_arn must not be empty.")
    if not isinstance(index_name, str) or not index_name.strip():
        raise ValueError("index_name must not be empty.")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
        raise ValueError("page_size must be a positive integer.")

    current = _as_utc(now or datetime.now(UTC))
    now_text = _format_utc(current)
    query_cutoff = f"{_format_utc(current + timedelta(hours=24))}\uffff"

    counts: dict[str, int | str] = {
        "status": "completed",
        "pages": 0,
        "queriedItems": 0,
        "eligibleItems": 0,
        "published": 0,
        "claimNotAcquired": 0,
        "alreadyNotified": 0,
        "notDueYet": 0,
        "departureMetaMissing": 0,
        "departureNotOpen": 0,
        "taskNoLongerOpen": 0,
        "claimLost": 0,
        "taskMissing": 0,
        "invalidItems": 0,
        "sentButNotFinalized": 0,
    }

    exclusive_start_key = None
    while True:
        query_args: dict[str, Any] = {
            "TableName": table_name,
            "IndexName": index_name,
            "KeyConditionExpression": "#gsiPk = :open AND #gsiSk <= :cutoff",
            "FilterExpression": (
                "attribute_not_exists(#lastLevel) OR #lastLevel < :maxLevel"
            ),
            "ExpressionAttributeNames": {
                "#gsiPk": "gsi1pk",
                "#gsiSk": "gsi1sk",
                "#lastLevel": "lastNotifiedLevel",
            },
            "ExpressionAttributeValues": {
                ":open": {"S": "OPEN"},
                ":cutoff": {"S": query_cutoff},
                ":maxLevel": {"N": str(MAX_NOTIFICATION_LEVEL)},
            },
            "Limit": page_size,
        }
        if exclusive_start_key:
            query_args["ExclusiveStartKey"] = exclusive_start_key

        response = dynamodb_client.query(**query_args)
        counts["pages"] += 1
        items = response.get("Items", [])
        counts["queriedItems"] += len(items)

        for raw_item in items:
            try:
                task = _extract_task(raw_item)
                if task["status"] != "OPEN":
                    # GSI reads are eventually consistent. The conditional claim
                    # below is the authoritative check; this avoids unnecessary work.
                    counts["claimNotAcquired"] += 1
                    continue

                level = determine_notification_level(task["dueAt"], current)
                if level is None:
                    counts["notDueYet"] += 1
                    continue
                if task["lastNotifiedLevel"] >= level:
                    counts["alreadyNotified"] += 1
                    continue
            except (KeyError, TypeError, ValueError) as exc:
                counts["invalidItems"] += 1
                LOGGER.warning("Skipping invalid task item: %s", exc)
                continue

            counts["eligibleItems"] += 1
            # Do not swallow errors from claim, SNS, or finalization. A failed
            # invocation must remain visible to Lambda metrics and alarms.
            result = _process_candidate(
                dynamodb_client=dynamodb_client,
                sns_client=sns_client,
                table_name=table_name,
                topic_arn=topic_arn,
                task=task,
                level=level,
                now=current,
            )
            if result == "published":
                counts["published"] += 1
            elif result == "claim_not_acquired":
                counts["claimNotAcquired"] += 1
            elif result == "departure_meta_missing":
                counts["departureMetaMissing"] += 1
            elif result == "departure_not_open":
                counts["departureNotOpen"] += 1
            elif result == "task_no_longer_open":
                counts["taskNoLongerOpen"] += 1
            elif result == "claim_lost":
                counts["claimLost"] += 1
            elif result == "task_missing":
                counts["taskMissing"] += 1
            elif result == "sent_but_not_finalized":
                counts["sentButNotFinalized"] += 1

        exclusive_start_key = response.get("LastEvaluatedKey")
        if not exclusive_start_key:
            break

    LOGGER.info("Sweeper run completed: %s", counts)
    return counts


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, int | str]:
    """AWS Lambda entry point."""
    del event, context  # The schedule event carries no business input.

    table_name = os.environ.get("TABLE_NAME", "").strip()
    topic_arn = os.environ.get("SNS_TOPIC_ARN", "").strip()
    index_name = os.environ.get("DUE_INDEX_NAME", INDEX_NAME).strip()

    if not table_name:
        raise RuntimeError("Missing required environment variable TABLE_NAME.")
    if not topic_arn:
        raise RuntimeError("Missing required environment variable SNS_TOPIC_ARN.")

    dynamodb_client = boto3.client("dynamodb")
    sns_client = boto3.client("sns")

    return run_sweeper(
        dynamodb_client=dynamodb_client,
        sns_client=sns_client,
        table_name=table_name,
        topic_arn=topic_arn,
        index_name=index_name,
    )
