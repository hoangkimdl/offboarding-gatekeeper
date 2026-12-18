
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.sweeper.app import determine_notification_level, run_sweeper

UTC = timezone.utc
NOW = datetime(2026, 12, 9, 1, 0, tzinfo=UTC)


class FakeClientError(Exception):
    def __init__(self, code: str, cancellation_reasons=None):
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
        }
        if cancellation_reasons is not None:
            self.response["CancellationReasons"] = cancellation_reasons


class FakeDynamoDB:
    def __init__(self, due_at: datetime, status: str = "OPEN"):
        self.task = {
            "PK": {"S": "DEP#dep_test"},
            "SK": {"S": "TASK#collect_company_assets"},
            "entityType": {"S": "TASK"},
            "departureId": {"S": "dep_test"},
            "taskId": {"S": "collect_company_assets"},
            "title": {"S": "Collect company assets"},
            "description": {"S": "Collect assigned company assets."},
            "ownerRole": {"S": "it"},
            "status": {"S": status},
            "dueAt": {
                "S": due_at.astimezone(UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
            },
            "lastNotifiedLevel": {"N": "-1"},
            "gsi1pk": {"S": "OPEN"},
            "gsi1sk": {
                "S": "2026-12-09T13:00:00Z#dep_test#collect_company_assets"
            },
        }
        self.meta = {
            "PK": {"S": "DEP#dep_test"},
            "SK": {"S": "META"},
            "employeeId": {"S": "EMP-TEST-001"},
            "employeeName": {"S": "Test Employee"},
            "department": {"S": "Engineering"},
            "lastWorkingDate": {"S": "2026-12-09"},
            "status": {"S": "OPEN"},
        }
        self.claim_blocked = False
        self.complete_on_task_read = False
        self.audit_items = []
        self.query_calls = 0

    def query(self, **kwargs):
        self.query_calls += 1
        return {"Items": [self.task]}

    def get_item(self, **kwargs):
        sort_key = kwargs["Key"]["SK"]["S"]

        if sort_key.startswith("TASK#"):
            if self.complete_on_task_read:
                self.task["status"] = {"S": "DONE"}
                self.task.pop("gsi1pk", None)
                self.task.pop("gsi1sk", None)

            return {"Item": self.task}

        return {"Item": self.meta}

    def update_item(self, **kwargs):
        update_expression = kwargs["UpdateExpression"]
        values = kwargs["ExpressionAttributeValues"]

        if "SET #claimToken" in update_expression:
            if self.claim_blocked:
                raise FakeClientError("ConditionalCheckFailedException")

            if self.task["status"]["S"] != "OPEN":
                raise FakeClientError("ConditionalCheckFailedException")

            current_level = int(
                self.task.get("lastNotifiedLevel", {"N": "-1"})["N"]
            )
            requested_level = int(values[":claim_level"]["N"])

            if current_level >= requested_level:
                raise FakeClientError("ConditionalCheckFailedException")

            current_claim_until = self.task.get(
                "notificationClaimUntil", {}
            ).get("S")

            now_text = values[":now"]["S"]

            if current_claim_until and current_claim_until > now_text:
                raise FakeClientError("ConditionalCheckFailedException")

            self.task["notificationClaimToken"] = values[":claim_token"]
            self.task["notificationClaimLevel"] = values[":claim_level"]
            self.task["notificationClaimUntil"] = values[":claim_until"]

            return {}

        if "REMOVE #claimToken" in update_expression:
            expected_token = values[":claim_token"]["S"]
            actual_token = self.task.get(
                "notificationClaimToken", {}
            ).get("S")

            if actual_token != expected_token:
                raise FakeClientError("ConditionalCheckFailedException")

            for name in (
                "notificationClaimToken",
                "notificationClaimLevel",
                "notificationClaimUntil",
            ):
                self.task.pop(name, None)

            return {}

        raise AssertionError(
            f"Unexpected UpdateExpression: {update_expression}"
        )

    def transact_write_items(self, **kwargs):
        update = kwargs["TransactItems"][0]["Update"]
        values = update["ExpressionAttributeValues"]

        claim_token = values[":claim_token"]["S"]
        actual_token = self.task.get(
            "notificationClaimToken", {}
        ).get("S")

        if (
            self.task["status"]["S"] != "OPEN"
            or actual_token != claim_token
        ):
            raise FakeClientError(
                "TransactionCanceledException",
                [
                    {"Code": "ConditionalCheckFailed"},
                    {"Code": "None"},
                ],
            )

        self.task["lastNotifiedLevel"] = values[":level"]
        self.task["lastNotifiedAt"] = values[":notified_at"]
        self.task["lastNotificationMessageId"] = values[":message_id"]

        for name in (
            "notificationClaimToken",
            "notificationClaimLevel",
            "notificationClaimUntil",
        ):
            self.task.pop(name, None)

        self.audit_items.append(
            kwargs["TransactItems"][1]["Put"]["Item"]
        )

        return {}


class FakeSNS:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.messages = []

    def publish(self, **kwargs):
        if self.fail:
            raise RuntimeError("simulated SNS failure")

        self.messages.append(kwargs)

        return {"MessageId": f"message-{len(self.messages)}"}


def _run(dynamodb, sns, now=NOW):
    return run_sweeper(
        dynamodb_client=dynamodb,
        sns_client=sns,
        table_name="offboarding-gatekeeper-dev",
        topic_arn=(
            "arn:aws:sns:ap-southeast-1:"
            "123456789012:task-notifications"
        ),
        now=now,
    )


def test_notification_level_boundaries():
    due = NOW + timedelta(hours=24)

    assert determine_notification_level(due, NOW) == 0
    assert determine_notification_level(NOW, NOW) == 1
    assert determine_notification_level(
        NOW - timedelta(hours=24), NOW
    ) == 2
    assert determine_notification_level(
        NOW - timedelta(hours=72), NOW
    ) == 3
    assert determine_notification_level(
        NOW + timedelta(hours=24, seconds=1), NOW
    ) is None


def test_notification_level_rejects_naive_datetime():
    with pytest.raises(ValueError, match="timezone-aware"):
        determine_notification_level(
            datetime(2026, 12, 9, 1, 0), NOW
        )


def test_run_sends_and_records_notification_and_audit():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    sns = FakeSNS()

    result = _run(dynamodb, sns)

    assert result["published"] == 1
    assert len(sns.messages) == 1
    assert "IT" in sns.messages[0]["Message"]
    assert "Test Employee" in sns.messages[0]["Message"]
    assert dynamodb.task["lastNotifiedLevel"]["N"] == "0"
    assert (
        dynamodb.task["lastNotificationMessageId"]["S"]
        == "message-1"
    )
    assert "notificationClaimToken" not in dynamodb.task
    assert len(dynamodb.audit_items) == 1
    assert (
        dynamodb.audit_items[0]["action"]["S"]
        == "TASK_REMINDER_SENT"
    )


def test_second_run_does_not_send_same_level_again():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    sns = FakeSNS()

    first = _run(dynamodb, sns)
    second = _run(dynamodb, sns)

    assert first["published"] == 1
    assert second["alreadyNotified"] == 1
    assert len(sns.messages) == 1


def test_completed_task_is_not_notified():
    dynamodb = FakeDynamoDB(
        NOW + timedelta(hours=12),
        status="DONE",
    )
    sns = FakeSNS()

    result = _run(dynamodb, sns)

    assert result["published"] == 0
    assert sns.messages == []


def test_task_completed_after_query_is_not_notified():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    dynamodb.complete_on_task_read = True
    sns = FakeSNS()

    result = _run(dynamodb, sns)

    assert result["published"] == 0
    assert result["taskNoLongerOpen"] == 1
    assert sns.messages == []
    assert dynamodb.task["status"]["S"] == "DONE"
    assert "notificationClaimToken" not in dynamodb.task


def test_completed_departure_is_not_notified():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    dynamodb.meta["status"] = {"S": "COMPLETED"}
    sns = FakeSNS()

    result = _run(dynamodb, sns)

    assert result["published"] == 0
    assert result["departureNotOpen"] == 1
    assert sns.messages == []
    assert "notificationClaimToken" not in dynamodb.task


def test_claim_conflict_does_not_publish():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    dynamodb.claim_blocked = True
    sns = FakeSNS()

    result = _run(dynamodb, sns)

    assert result["claimNotAcquired"] == 1
    assert sns.messages == []


def test_sns_failure_releases_claim_and_does_not_mark_level():
    dynamodb = FakeDynamoDB(NOW + timedelta(hours=12))
    sns = FakeSNS(fail=True)

    with pytest.raises(RuntimeError, match="simulated SNS failure"):
        _run(dynamodb, sns)

    assert dynamodb.task["lastNotifiedLevel"]["N"] == "-1"
    assert "notificationClaimToken" not in dynamodb.task


def test_repeated_runs_send_each_escalation_level_once():
    due_at = NOW + timedelta(hours=12)
    dynamodb = FakeDynamoDB(due_at)
    sns = FakeSNS()

    first = _run(dynamodb, sns, NOW)
    second = _run(dynamodb, sns, due_at)
    third = _run(dynamodb, sns, due_at + timedelta(hours=24))
    fourth = _run(dynamodb, sns, due_at + timedelta(hours=72))

    assert [
        first["published"],
        second["published"],
        third["published"],
        fourth["published"],
    ] == [1, 1, 1, 1]

    assert [
        message["Subject"].split(":")[0]
        for message in sns.messages
    ] == [
        "[Offboarding Gatekeeper] UPCOMING_DEADLINE",
        "[Offboarding Gatekeeper] TASK_DUE",
        "[Offboarding Gatekeeper] OVERDUE_24_HOURS",
        "[Offboarding Gatekeeper] ESCALATION_72_HOURS",
    ]

    assert dynamodb.task["lastNotifiedLevel"]["N"] == "3"


def test_first_run_after_long_outage_sends_only_highest_level():
    due_at = NOW - timedelta(hours=96)
    dynamodb = FakeDynamoDB(due_at)
    sns = FakeSNS()

    result = _run(dynamodb, sns, NOW)

    assert result["published"] == 1
    assert len(sns.messages) == 1
    assert "ESCALATION_72_HOURS" in sns.messages[0]["Subject"]
    assert dynamodb.task["lastNotifiedLevel"]["N"] == "3"
