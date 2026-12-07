import unittest

from unittest.mock import Mock

from datetime import datetime, timezone

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

from src.api.task_service import (
    TaskConflictError,
    complete_task,
    waive_task,
    TaskForbiddenError,
    TaskNotFoundError,
    _authorize_task_owner,
    get_task_for_completion,
)


class TestTaskCompletionAuthorization(unittest.TestCase):

    def test_allows_hr_to_complete_hr_task(self):
        result = _authorize_task_owner(
            owner_role="hr",
            actor_roles={"hr"},
        )
        self.assertEqual(result, "hr")

    def test_allows_it_to_complete_it_task(self):
        result = _authorize_task_owner(
            owner_role="it",
            actor_roles={"it"},
        )
        self.assertEqual(result, "it")

    def test_allows_finance_to_complete_finance_task(self):
        result = _authorize_task_owner(
            owner_role="finance",
            actor_roles={"finance"},
        )
        self.assertEqual(result, "finance")

    def test_allows_matching_role_among_multiple_roles(self):
        result = _authorize_task_owner(
            owner_role="it",
            actor_roles={"hr", "it"},
        )
        self.assertEqual(result, "it")

    def test_normalizes_role_names(self):
        result = _authorize_task_owner(
            owner_role=" HR ",
            actor_roles={"hr"},
        )
        self.assertEqual(result, "hr")

    def test_rejects_unrelated_role(self):
        with self.assertRaises(TaskForbiddenError):
            _authorize_task_owner(
                owner_role="finance",
                actor_roles={"hr"},
            )

    def test_rejects_invalid_owner_role(self):
        with self.assertRaises(ValueError):
            _authorize_task_owner(
                owner_role="admin",
                actor_roles={"admin"},
            )

    def test_rejects_invalid_actor_roles_type(self):
        with self.assertRaises(ValueError):
            _authorize_task_owner(
                owner_role="hr",
                actor_roles=123,
            )

class TestGetTaskForCompletion(unittest.TestCase):

    def setUp(self):
        serializer = TypeSerializer()

        self.task = {
            "PK": "DEP#DEP-TEST-001",
            "SK": "TASK#collect_company_assets",
            "entityType": "TASK",
            "departureId": "DEP-TEST-001",
            "taskId": "collect_company_assets",
            "ownerRole": "it",
            "status": "OPEN",
            "title": "Collect company assets",
        }

        self.serialized_task = {
            key: serializer.serialize(value)
            for key, value in self.task.items()
        }

        self.client = Mock()
        self.client.get_item.return_value = {
            "Item": self.serialized_task
        }

    def test_reads_task_with_strong_consistency(self):
        result = get_task_for_completion(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="DEP-TEST-001",
            task_id="collect_company_assets",
        )

        self.assertEqual(result["taskId"], "collect_company_assets")
        self.assertEqual(result["status"], "OPEN")
        self.assertEqual(result["ownerRole"], "it")

        self.client.get_item.assert_called_once_with(
            TableName="OffboardingWorkflow",
            Key={
                "PK": {"S": "DEP#DEP-TEST-001"},
                "SK": {"S": "TASK#collect_company_assets"},
            },
            ConsistentRead=True,
        )

    def test_raises_when_task_does_not_exist(self):
        self.client.get_item.return_value = {}

        with self.assertRaises(TaskNotFoundError):
            get_task_for_completion(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                departure_id="DEP-TEST-001",
                task_id="unknown_task",
            )

    def test_rejects_task_that_is_not_open(self):
        self.task["status"] = "DONE"

        serializer = TypeSerializer()
        self.client.get_item.return_value = {
            "Item": {
                key: serializer.serialize(value)
                for key, value in self.task.items()
            }
        }

        with self.assertRaises(TaskConflictError):
            get_task_for_completion(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                departure_id="DEP-TEST-001",
                task_id="collect_company_assets",
            )

    def test_rejects_empty_task_id(self):
        with self.assertRaises(ValueError):
            get_task_for_completion(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                departure_id="DEP-TEST-001",
                task_id=" ",
            )

        self.client.get_item.assert_not_called()

class FakeTransactionError(Exception):

    def __init__(self, cancellation_codes):
        super().__init__("Transaction cancelled.")
        self.response = {
            "Error": {
                "Code": "TransactionCanceledException"
            },
            "CancellationReasons": [
                {"Code": code}
                for code in cancellation_codes
            ],
        }


class TestCompleteTask(unittest.TestCase):

    def setUp(self):
        serializer = TypeSerializer()

        self.task = {
            "PK": "DEP#DEP-TEST-001",
            "SK": "TASK#collect_company_assets",
            "entityType": "TASK",
            "departureId": "DEP-TEST-001",
            "taskId": "collect_company_assets",
            "ownerRole": "it",
            "status": "OPEN",
        }

        self.serialized_task = {
            key: serializer.serialize(value)
            for key, value in self.task.items()
        }

        self.client = Mock()
        self.serialized_meta = {
            key: serializer.serialize(value)
            for key, value in {
                "PK": "DEP#DEP-TEST-001",
                "SK": "META",
                "status": "OPEN",
                "openCount": 8,
                "employeeId": "EMP-DEMO-001",
            }.items()
        }

        def read_item(**kwargs):
            sort_key = kwargs["Key"]["SK"]["S"]
            if sort_key == "META":
                return {"Item": self.serialized_meta}
            return {"Item": self.serialized_task}

        self.client.get_item.side_effect = read_item

        self.now = datetime(
            2026, 12, 1, 2, 0,
            tzinfo=timezone.utc,
        )

    def call_complete_task(self, actor_roles=None):
        if actor_roles is None:
            actor_roles = {"it"}

        return complete_task(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="DEP-TEST-001",
            task_id="collect_company_assets",
            actor_sub="user-test-001",
            actor_roles=actor_roles,
            now=self.now,
        )

    def test_completes_task_successfully(self):
        
        result = self.call_complete_task()

        self.assertEqual(result["taskId"], "collect_company_assets")
        self.assertEqual(result["status"], "DONE")
        self.assertEqual(result["completedByRole"], "it")
        self.assertEqual(
            result["completedAt"],
            "2026-12-01T02:00:00Z",
        )

        self.client.transact_write_items.assert_called_once()

    def test_rejects_missing_employee_id(self):
        self.serialized_meta.pop("employeeId")

        with self.assertRaisesRegex(
            TaskConflictError,
            "invalid employee guard key",
        ):
            self.call_complete_task()

        self.client.transact_write_items.assert_not_called()

    def test_rejects_invalid_employee_id(self):
        serializer = TypeSerializer()

        invalid_values = [
            "",
            "   ",
            123,
            None,
        ]

        for value in invalid_values:
            with self.subTest(employee_id=value):
                self.serialized_meta["employeeId"] = (
                    serializer.serialize(value)
                )

                with self.assertRaisesRegex(
                    TaskConflictError,
                    "invalid employee guard key",
                ):
                    self.call_complete_task()

                self.client.transact_write_items.assert_not_called()

    def test_builds_three_transaction_operations(self):
        self.call_complete_task()

        call_kwargs = (
            self.client.transact_write_items.call_args.kwargs
        )

        operations = call_kwargs["TransactItems"]

        self.assertEqual(len(operations), 3)

        self.assertIn("Update", operations[0])
        self.assertIn("Update", operations[1])
        self.assertIn("Put", operations[2])

    def test_task_update_changes_status_and_removes_gsi(self):
        self.call_complete_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        task_update = operations[0]["Update"]

        self.assertIn(
            "#status = :open",
            task_update["ConditionExpression"],
        )

        self.assertIn(
            "REMOVE #gsi1pk, #gsi1sk",
            task_update["UpdateExpression"],
        )

        self.assertEqual(
            task_update["ExpressionAttributeValues"][":done"],
            {"S": "DONE"},
        )

    def test_meta_update_decrements_open_count(self):
        self.call_complete_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        meta_update = operations[1]["Update"]

        self.assertIn(
            "#openCount = :expected",
            meta_update["ConditionExpression"],
        )

        self.assertEqual(
            meta_update["ExpressionAttributeValues"][":decrement"],
            {"N": "-1"},
        )

    def test_creates_task_completed_audit_record(self):
        result = self.call_complete_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        raw_audit = operations[2]["Put"]["Item"]

        deserializer = TypeDeserializer()

        audit = {
            key: deserializer.deserialize(value)
            for key, value in raw_audit.items()
        }

        self.assertEqual(audit["action"], "TASK_COMPLETED")
        self.assertEqual(audit["actorSub"], "user-test-001")
        self.assertEqual(audit["actorRole"], "it")
        self.assertEqual(
            audit["details"]["taskId"],
            "collect_company_assets",
        )
        self.assertEqual(audit["auditId"], result["auditId"])

    def test_rejects_wrong_role_without_transaction(self):
        with self.assertRaises(TaskForbiddenError):
            self.call_complete_task({"hr"})

        self.client.transact_write_items.assert_not_called()

    def test_handles_task_concurrency_conflict(self):
        self.client.transact_write_items.side_effect = (
            FakeTransactionError([
                "ConditionalCheckFailed",
                "None",
                "None",
            ])
        )

        with self.assertRaises(TaskConflictError):
            self.call_complete_task()

    def test_handles_meta_condition_conflict(self):
        self.client.transact_write_items.side_effect = (
            FakeTransactionError([
                "None",
                "ConditionalCheckFailed",
                "None",
            ])
        )

        with self.assertRaises(TaskConflictError):
            self.call_complete_task()

    def test_releases_employee_guard_when_last_task_completes(self):
        self.serialized_meta = {
            key: TypeSerializer().serialize(value)
            for key, value in {
                "PK": "DEP#DEP-TEST-001",
                "SK": "META",
                "status": "OPEN",
                "openCount": 1,
                "employeeId": "EMP-DEMO-001",
            }.items()
        }

        self.call_complete_task()
        operations = self.client.transact_write_items.call_args.kwargs[
            "TransactItems"
        ]

        self.assertEqual(len(operations), 4)
        self.assertEqual(
            operations[1]["Update"]["ExpressionAttributeValues"][":completed"],
            {"S": "COMPLETED"},
        )
        self.assertIn("Delete", operations[2])
        self.assertEqual(
    operations[2]["Delete"]["ConditionExpression"],
    "attribute_exists(#pk) AND #departureId = :departure_id",
)
        self.assertEqual(
            operations[2]["Delete"]["ExpressionAttributeValues"][
                ":departure_id"
            ],
            {"S": "DEP-TEST-001"},
        )
        self.assertEqual(
            operations[2]["Delete"]["Key"]["PK"]["S"],
            "EMP#EMP-DEMO-001",
        )

    def test_retries_cancelled_transaction_after_count_race_without_reasons(self):
        class BotoStyleTransactionError(Exception):
            response = {
                "Error": {
                    "Code": "TransactionCanceledException",
                    "Message": "Transaction cancelled.",
                }
            }

        calls = 0

        def transact(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                self.serialized_meta = {
                    key: TypeSerializer().serialize(value)
                    for key, value in {
                        "PK": "DEP#DEP-TEST-001",
                        "SK": "META",
                        "status": "OPEN",
                        "openCount": 1,
                        "employeeId": "EMP-DEMO-001",
                    }.items()
                }
                raise BotoStyleTransactionError()

        self.serialized_meta = {
            key: TypeSerializer().serialize(value)
            for key, value in {
                "PK": "DEP#DEP-TEST-001",
                "SK": "META",
                "status": "OPEN",
                "openCount": 2,
                "employeeId": "EMP-DEMO-001",
            }.items()
        }
        self.client.transact_write_items.side_effect = transact

        self.call_complete_task()

        self.assertEqual(calls, 2)
        retry_operations = self.client.transact_write_items.call_args.kwargs[
            "TransactItems"
        ]
        self.assertEqual(len(retry_operations), 4)

class TestWaiveTask(unittest.TestCase):

    def setUp(self):
        serializer = TypeSerializer()

        self.task = {
            "PK": "DEP#DEP-TEST-001",
            "SK": "TASK#collect_company_assets",
            "entityType": "TASK",
            "departureId": "DEP-TEST-001",
            "taskId": "collect_company_assets",
            "ownerRole": "it",
            "status": "OPEN",
        }

        self.serialized_task = {
            key: serializer.serialize(value)
            for key, value in self.task.items()
        }

        self.client = Mock()
        self.serialized_meta = {
            key: serializer.serialize(value)
            for key, value in {
                "PK": "DEP#DEP-TEST-001",
                "SK": "META",
                "status": "OPEN",
                "openCount": 8,
                "employeeId": "EMP-DEMO-001",
            }.items()
        }

        def read_item(**kwargs):
            sort_key = kwargs["Key"]["SK"]["S"]
            if sort_key == "META":
                return {"Item": self.serialized_meta}
            return {"Item": self.serialized_task}

        self.client.get_item.side_effect = read_item

        self.now = datetime(
            2026, 12, 1, 2, 0,
            tzinfo=timezone.utc,
        )

    def call_waive_task(self, actor_roles=None, reason="Employee is exempted."):
        if actor_roles is None:
            actor_roles = {"hr"}

        return waive_task(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="DEP-TEST-001",
            task_id="collect_company_assets",
            actor_sub="user-hr-001",
            actor_roles=actor_roles,
            reason=reason,
            now=self.now,
        )

    def test_waives_task_successfully(self):
        result = self.call_waive_task()

        self.assertEqual(
            result["departureId"],
            "DEP-TEST-001",
        )
        self.assertEqual(
            result["taskId"],
            "collect_company_assets",
        )
        self.assertEqual(result["status"], "WAIVED")
        self.assertEqual(result["waivedByRole"], "hr")
        self.assertEqual(
            result["waiverReason"],
            "Employee is exempted.",
        )
        self.assertEqual(
            result["waivedAt"],
            "2026-12-01T02:00:00Z",
        )

        self.client.transact_write_items.assert_called_once()

    def test_allows_hr_with_multiple_roles(self):
        result = self.call_waive_task(
            actor_roles={"hr", "it"},
        )

        self.assertEqual(result["status"], "WAIVED")
        self.assertEqual(result["waivedByRole"], "hr")

    def test_rejects_non_hr_without_transaction(self):
        with self.assertRaises(TaskForbiddenError):
            self.call_waive_task({"it"})

        self.client.get_item.assert_not_called()
        self.client.transact_write_items.assert_not_called()

    def test_rejects_empty_reason(self):
        with self.assertRaises(ValueError):
            self.call_waive_task(reason="   ")

        self.client.get_item.assert_not_called()
        self.client.transact_write_items.assert_not_called()

    def test_rejects_reason_exceeding_maximum_length(self):
        with self.assertRaises(ValueError):
            self.call_waive_task(reason="A" * 501)

        self.client.get_item.assert_not_called()
        self.client.transact_write_items.assert_not_called()

    def test_builds_three_transaction_operations(self):
        self.call_waive_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        self.assertEqual(len(operations), 3)
        self.assertIn("Update", operations[0])
        self.assertIn("Update", operations[1])
        self.assertIn("Put", operations[2])

    def test_task_update_changes_status_and_removes_gsi(self):
        self.call_waive_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        task_update = operations[0]["Update"]

        self.assertIn(
            "#status = :open",
            task_update["ConditionExpression"],
        )

        self.assertIn(
            "REMOVE #gsi1pk, #gsi1sk",
            task_update["UpdateExpression"],
        )

        values = task_update["ExpressionAttributeValues"]

        self.assertEqual(values[":waived"], {"S": "WAIVED"})
        self.assertEqual(
            values[":reason"],
            {"S": "Employee is exempted."},
        )

    def test_meta_update_decrements_open_count(self):
        self.call_waive_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        meta_update = operations[1]["Update"]

        self.assertIn(
            "#openCount = :expected",
            meta_update["ConditionExpression"],
        )

        self.assertEqual(
            meta_update["ExpressionAttributeValues"][":decrement"],
            {"N": "-1"},
        )

    def test_creates_task_waived_audit_record(self):
        result = self.call_waive_task()

        operations = (
            self.client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        raw_audit = operations[2]["Put"]["Item"]

        deserializer = TypeDeserializer()

        audit = {
            key: deserializer.deserialize(value)
            for key, value in raw_audit.items()
        }

        self.assertEqual(audit["action"], "TASK_WAIVED")
        self.assertEqual(audit["actorSub"], "user-hr-001")
        self.assertEqual(audit["actorRole"], "hr")
        self.assertEqual(
            audit["details"]["taskId"],
            "collect_company_assets",
        )
        self.assertEqual(
            audit["details"]["reason"],
            "Employee is exempted.",
        )
        self.assertEqual(audit["auditId"], result["auditId"])

    def test_handles_task_concurrency_conflict(self):
        self.client.transact_write_items.side_effect = (
            FakeTransactionError([
                "ConditionalCheckFailed",
                "None",
                "None",
            ])
        )

        with self.assertRaises(TaskConflictError):
            self.call_waive_task()

    def test_releases_employee_guard_when_last_task_is_waived(self):
        self.serialized_meta = {
            key: TypeSerializer().serialize(value)
            for key, value in {
                "PK": "DEP#DEP-TEST-001",
                "SK": "META",
                "status": "OPEN",
                "openCount": 1,
                "employeeId": "EMP-DEMO-001",
            }.items()
        }

        self.call_waive_task()
        operations = self.client.transact_write_items.call_args.kwargs[
            "TransactItems"
        ]

        self.assertEqual(len(operations), 4)
        self.assertEqual(
            operations[1]["Update"]["ExpressionAttributeValues"][":completed"],
            {"S": "COMPLETED"},
        )
        self.assertIn("Delete", operations[2])
        self.assertEqual(
    operations[2]["Delete"]["ConditionExpression"],
    "attribute_exists(#pk) AND #departureId = :departure_id",
)
        self.assertEqual(
            operations[2]["Delete"]["ExpressionAttributeValues"][
                ":departure_id"
            ],
            {"S": "DEP-TEST-001"},
        )

    def test_maps_boto_style_task_conflict_without_cancellation_reasons(self):
        class BotoStyleTransactionError(Exception):
            response = {
                "Error": {
                    "Code": "TransactionCanceledException",
                    "Message": "Transaction cancelled.",
                }
            }

        done_task = dict(self.task, status="DONE")
        self.client.transact_write_items.side_effect = BotoStyleTransactionError()
        self.client.get_item.side_effect = [
            {"Item": self.serialized_task},
            {"Item": self.serialized_meta},
            {
                "Item": {
                    key: TypeSerializer().serialize(value)
                    for key, value in done_task.items()
                }
            },
        ]

        with self.assertRaises(TaskConflictError):
            self.call_waive_task()

    def test_handles_meta_condition_conflict(self):
        self.client.transact_write_items.side_effect = (
            FakeTransactionError([
                "None",
                "ConditionalCheckFailed",
                "None",
            ])
        )

        with self.assertRaises(TaskConflictError):
            self.call_waive_task()

    def test_rejects_task_that_is_not_open(self):
        self.task["status"] = "DONE"

        self.serialized_task = {
            key: TypeSerializer().serialize(value)
            for key, value in self.task.items()
        }

        with self.assertRaises(TaskConflictError):
            self.call_waive_task()

        self.client.transact_write_items.assert_not_called()

if __name__ == "__main__":
    unittest.main()
