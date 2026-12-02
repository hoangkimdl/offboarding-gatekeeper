
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.api.task_service import (
    build_task_items,
    load_checklist,
    validate_task_definitions,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CHECKLIST_PATH = (
    PROJECT_ROOT / "templates" / "offboarding-checklist.json"
)


class TestTaskService(unittest.TestCase):

    def setUp(self):
        self.tasks = load_checklist(CHECKLIST_PATH)

        self.created_at = datetime(
            2026, 12, 1, 9, 0,
            tzinfo=timezone(timedelta(hours=7)),
        )

    def build_items(self):
        return build_task_items(
            departure_id="DEP-TEST-001",
            last_working_date="2026-12-15",
            created_at=self.created_at,
            task_definitions=self.tasks,
        )

    def test_load_checklist_returns_8_tasks(self):
        self.assertEqual(len(self.tasks), 8)

    def test_build_task_items_returns_8_records(self):
        items = self.build_items()

        self.assertEqual(len(items), 8)

    def test_task_has_correct_dynamodb_keys(self):
        items = self.build_items()

        for item in items:
            self.assertEqual(item["PK"], "DEP#DEP-TEST-001")
            self.assertTrue(item["SK"].startswith("TASK#"))
            self.assertEqual(item["entityType"], "TASK")

    def test_all_tasks_start_as_open(self):
        items = self.build_items()

        for item in items:
            self.assertEqual(item["status"], "OPEN")

    def test_task_has_correct_owner_roles(self):
        items = self.build_items()

        owners = {item["ownerRole"] for item in items}

        self.assertEqual(owners, {"hr", "it", "finance"})

    def test_due_dates_are_calculated_correctly(self):
        items = self.build_items()

        tasks_by_id = {
            item["taskId"]: item for item in items
        }

        self.assertEqual(
            tasks_by_id["conduct_exit_interview"]["dueDate"],
            "2026-12-12",
        )

        self.assertEqual(
            tasks_by_id["collect_company_assets"]["dueDate"],
            "2026-12-15",
        )

        self.assertEqual(
            tasks_by_id["settle_outstanding_expenses"]["dueDate"],
            "2026-12-18",
        )

    def test_due_time_is_08_00_vietnam_time(self):
        items = self.build_items()

        for item in items:
            self.assertTrue(item["dueAt"].endswith("T01:00:00Z"))

    def test_open_tasks_have_gsi_attributes(self):
        items = self.build_items()

        for item in items:
            self.assertEqual(item["gsi1pk"], "OPEN")
            self.assertTrue(item["gsi1sk"].startswith(item["dueAt"]))

    def test_task_ids_are_unique(self):
        items = self.build_items()

        task_ids = [item["taskId"] for item in items]

        self.assertEqual(len(task_ids), len(set(task_ids)))

    def test_rejects_naive_created_at(self):
        naive_datetime = datetime(2026, 12, 1, 9, 0)

        with self.assertRaises(ValueError):
            build_task_items(
                departure_id="DEP-TEST-001",
                last_working_date="2026-12-15",
                created_at=naive_datetime,
                task_definitions=self.tasks,
            )

    def test_requires_exact_iso_calendar_date_format(self):
        for invalid_date in ("20261215", "2026-W51-2"):
            with self.subTest(invalid_date=invalid_date):
                with self.assertRaises(ValueError):
                    build_task_items(
                        departure_id="DEP-TEST-001",
                        last_working_date=invalid_date,
                        created_at=self.created_at,
                        task_definitions=self.tasks,
                    )

    def test_rejects_missing_required_field(self):
        invalid_tasks = [dict(task) for task in self.tasks]
        del invalid_tasks[0]["description"]

        with self.assertRaises(ValueError):
            validate_task_definitions(invalid_tasks)

    def test_rejects_duplicate_task_ids(self):
        invalid_tasks = [dict(task) for task in self.tasks]
        invalid_tasks[1]["taskId"] = invalid_tasks[0]["taskId"]

        with self.assertRaises(ValueError):
            validate_task_definitions(invalid_tasks)


if __name__ == "__main__":
    unittest.main()
