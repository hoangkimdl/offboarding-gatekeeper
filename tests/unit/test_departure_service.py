
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

from src.api.departure_service import (
    DepartureConflictError,
    build_departure_records,
    build_transact_items,
    create_departure,
)
from src.api.task_service import load_checklist


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHECKLIST_PATH = (
    PROJECT_ROOT / "templates" / "offboarding-checklist.json"
)


class TestDepartureService(unittest.TestCase):

    def setUp(self):
        self.tasks = load_checklist(CHECKLIST_PATH)

        self.created_at = datetime(
            2026, 12, 1, 2, 0,
            tzinfo=timezone.utc,
        )

    def default_arguments(self):
        return {
            "employee_id": "EMP-DEMO-001",
            "employee_name": "Nguyen Van A",
            "department": "Engineering",
            "last_working_date": "2026-12-15",
            "actor_sub": "demo-hr-sub",
            "actor_role": "hr",
            "task_definitions": self.tasks,
            "departure_id": "dep_test_001",
            "now": self.created_at,
        }

    def build_records(self, **overrides):
        arguments = self.default_arguments()
        arguments.update(overrides)

        return build_departure_records(**arguments)

    def test_builds_meta_eight_tasks_audit_and_employee_guard(self):
        records = self.build_records()

        self.assertEqual(
            set(records.keys()),
            {"departure", "tasks", "audit", "employeeGuard"},
        )
        self.assertEqual(len(records["tasks"]), 8)

        self.assertEqual(
            records["employeeGuard"]["PK"],
            "EMP#EMP-DEMO-001",
        )
        self.assertEqual(
            records["employeeGuard"]["SK"],
            "ACTIVE_DEPARTURE",
        )
        self.assertEqual(
            records["employeeGuard"]["departureId"],
            records["departure"]["departureId"],
        )

        total_records = 1 + len(records["tasks"]) + 1 + 1
        self.assertEqual(total_records, 11)

    def test_departure_meta_has_correct_initial_values(self):
        records = self.build_records()
        meta = records["departure"]

        self.assertEqual(meta["PK"], "DEP#dep_test_001")
        self.assertEqual(meta["SK"], "META")
        self.assertEqual(meta["entityType"], "DEPARTURE")
        self.assertEqual(meta["status"], "OPEN")
        self.assertEqual(meta["totalTasks"], 8)
        self.assertEqual(meta["openCount"], 8)
        self.assertEqual(meta["employeeId"], "EMP-DEMO-001")
        self.assertEqual(meta["lastWorkingDate"], "2026-12-15")

    def test_tasks_have_correct_keys_and_initial_status(self):
        records = self.build_records()
        tasks = records["tasks"]

        keys = [
            (item["PK"], item["SK"])
            for item in tasks
        ]

        self.assertEqual(len(keys), 8)
        self.assertEqual(len(keys), len(set(keys)))

        for task in tasks:
            self.assertEqual(task["PK"], "DEP#dep_test_001")
            self.assertTrue(task["SK"].startswith("TASK#"))
            self.assertEqual(task["entityType"], "TASK")
            self.assertEqual(task["status"], "OPEN")
            self.assertEqual(task["gsi1pk"], "OPEN")

    def test_initial_audit_record_is_created(self):
        records = self.build_records()
        audit = records["audit"]

        self.assertEqual(audit["PK"], "DEP#dep_test_001")
        self.assertTrue(audit["SK"].startswith("AUDIT#"))
        self.assertEqual(audit["entityType"], "AUDIT")
        self.assertEqual(audit["action"], "DEPARTURE_CREATED")
        self.assertEqual(audit["actorSub"], "demo-hr-sub")
        self.assertEqual(audit["actorRole"], "hr")
        self.assertEqual(audit["details"]["totalTasks"], 8)

    def test_rejects_non_hr_creator(self):
        with self.assertRaises(ValueError):
            self.build_records(actor_role="it")

    def test_rejects_invalid_last_working_date(self):
        with self.assertRaises(ValueError):
            self.build_records(
                last_working_date="15-12-2026"
            )

        for invalid_date in ("20261215", "2026-W51-2"):
            with self.subTest(invalid_date=invalid_date):
                with self.assertRaises(ValueError):
                    self.build_records(last_working_date=invalid_date)

    def test_rejects_incomplete_checklist(self):
        invalid_tasks = [
            dict(task) for task in self.tasks
        ]
        del invalid_tasks[0]["description"]

        with self.assertRaises(ValueError):
            self.build_records(
                task_definitions=invalid_tasks
            )

    def test_builds_eleven_conditional_put_operations(self):
        records = self.build_records()

        operations = build_transact_items(
            table_name="OffboardingWorkflow",
            records=records,
        )

        self.assertEqual(len(operations), 11)

        guard_item = operations[-1]["Put"]["Item"]
        self.assertEqual(guard_item["PK"]["S"], "EMP#EMP-DEMO-001")
        self.assertEqual(guard_item["SK"]["S"], "ACTIVE_DEPARTURE")

        for operation in operations:
            self.assertIn("Put", operation)

            put = operation["Put"]

            self.assertEqual(
                put["TableName"],
                "OffboardingWorkflow",
            )

            self.assertEqual(
                put["ConditionExpression"],
                "attribute_not_exists(#pk) "
                "AND attribute_not_exists(#sk)",
            )

            self.assertIn("PK", put["Item"])
            self.assertIn("SK", put["Item"])

        self.assertEqual(
            operations[0]["Put"]["Item"]["SK"]["S"],
            "META",
        )

    def test_create_departure_calls_transaction_once(self):
        client = Mock()

        arguments = self.default_arguments()

        result = create_departure(
            dynamodb_client=client,
            table_name="OffboardingWorkflow",
            **arguments,
        )

        client.transact_write_items.assert_called_once()

        sent_operations = (
            client.transact_write_items.call_args.kwargs[
                "TransactItems"
            ]
        )

        self.assertEqual(len(sent_operations), 11)
        self.assertEqual(result["departureId"], "dep_test_001")
        self.assertEqual(result["status"], "OPEN")
        self.assertEqual(result["totalTasks"], 8)
        self.assertEqual(result["openCount"], 8)
        self.assertEqual(len(result["taskIds"]), 8)

    def test_maps_boto_style_employee_guard_conflict_without_reasons(self):
        class BotoStyleTransactionError(Exception):
            response = {
                "Error": {
                    "Code": "TransactionCanceledException",
                    "Message": "Transaction cancelled.",
                }
            }

        client = Mock()
        client.transact_write_items.side_effect = BotoStyleTransactionError()
        client.get_item.return_value = {
            "Item": {"PK": {"S": "EMP#EMP-DEMO-001"}}
        }

        with self.assertRaises(DepartureConflictError):
            create_departure(
                dynamodb_client=client,
                table_name="OffboardingWorkflow",
                **self.default_arguments(),
            )

        guard_read = client.get_item.call_args.kwargs
        self.assertEqual(
            guard_read["Key"]["PK"]["S"],
            "EMP#EMP-DEMO-001",
        )

    def test_does_not_mislabel_unrelated_transaction_cancellation(self):
        class BotoStyleTransactionError(Exception):
            response = {
                "Error": {
                    "Code": "TransactionCanceledException",
                    "Message": "Transaction cancelled.",
                }
            }

        client = Mock()
        client.transact_write_items.side_effect = BotoStyleTransactionError()
        client.get_item.return_value = {}

        with self.assertRaises(BotoStyleTransactionError):
            create_departure(
                dynamodb_client=client,
                table_name="OffboardingWorkflow",
                **self.default_arguments(),
            )

    def test_maps_transaction_conditional_failure_with_reasons(self):
        class BotoStyleTransactionError(Exception):
            response = {
                "Error": {
                    "Code": "TransactionCanceledException",
                    "Message": "Transaction cancelled.",
                },
                "CancellationReasons": (
                    [{"Code": "None"} for _ in range(10)]
                    + [{"Code": "ConditionalCheckFailed"}]
                ),
            }

        client = Mock()
        client.transact_write_items.side_effect = (
            BotoStyleTransactionError()
        )

        with self.assertRaises(DepartureConflictError):
            create_departure(
                dynamodb_client=client,
                table_name="OffboardingWorkflow",
                **self.default_arguments(),
            )

        client.get_item.assert_not_called()

if __name__ == "__main__":
    unittest.main()
