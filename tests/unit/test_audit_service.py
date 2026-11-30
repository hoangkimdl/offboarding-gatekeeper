
import unittest
from datetime import datetime, timezone, timedelta

from src.api.audit_service import build_audit_item


class TestAuditService(unittest.TestCase):

    def setUp(self):
        self.timestamp = datetime(
            2026, 11, 30, 8, 0, 0,
            tzinfo=timezone.utc,
        )

        self.valid_data = {
            "departure_id": "dep-001",
            "action": "DEPARTURE_CREATED",
            "actor_sub": "user-001",
            "actor_role": "hr",
            "timestamp": self.timestamp,
        }

    def test_builds_valid_audit_item(self):
        item = build_audit_item(
            **self.valid_data,
            audit_id="audit-001",
            details={"employeeId": "emp-001"},
        )

        self.assertEqual(item["PK"], "DEP#dep-001")
        self.assertEqual(
            item["SK"],
            "AUDIT#2026-11-30T08:00:00Z#audit-001",
        )
        self.assertEqual(item["entityType"], "AUDIT")
        self.assertEqual(item["departureId"], "dep-001")
        self.assertEqual(item["auditId"], "audit-001")
        self.assertEqual(item["action"], "DEPARTURE_CREATED")
        self.assertEqual(item["actorSub"], "user-001")
        self.assertEqual(item["actorRole"], "hr")
        self.assertEqual(
            item["timestamp"],
            "2026-11-30T08:00:00Z",
        )
        self.assertEqual(
            item["details"],
            {"employeeId": "emp-001"},
        )

    def test_generates_audit_id_when_not_provided(self):
        item = build_audit_item(**self.valid_data)

        self.assertTrue(item["auditId"])
        self.assertEqual(len(item["auditId"]), 32)

    def test_converts_timestamp_to_utc(self):
        local_timestamp = datetime(
            2026, 11, 30, 15, 0, 0,
            tzinfo=timezone(timedelta(hours=7)),
        )

        item = build_audit_item(
            **{
                **self.valid_data,
                "timestamp": local_timestamp,
            },
            audit_id="audit-002",
        )

        self.assertEqual(
            item["timestamp"],
            "2026-11-30T08:00:00Z",
        )

    def test_normalizes_actor_role_to_lowercase(self):
        item = build_audit_item(
            **{
                **self.valid_data,
                "actor_role": "HR",
            },
            audit_id="audit-003",
        )

        self.assertEqual(item["actorRole"], "hr")

    def test_uses_empty_details_when_none(self):
        item = build_audit_item(
            **self.valid_data,
            audit_id="audit-004",
        )

        self.assertEqual(item["details"], {})

    def test_copies_details_mapping(self):
        details = {"reason": "Employee resignation"}

        item = build_audit_item(
            **self.valid_data,
            audit_id="audit-005",
            details=details,
        )

        self.assertEqual(item["details"], details)
        self.assertIsNot(item["details"], details)

    def test_rejects_empty_required_text(self):
        for field in (
            "departure_id",
            "action",
            "actor_sub",
            "actor_role",
        ):
            with self.subTest(field=field):
                data = {
                    **self.valid_data,
                    field: "   ",
                }

                with self.assertRaises(ValueError):
                    build_audit_item(**data)

    def test_rejects_non_string_required_text(self):
        for field in (
            "departure_id",
            "action",
            "actor_sub",
            "actor_role",
        ):
            with self.subTest(field=field):
                data = {
                    **self.valid_data,
                    field: 123,
                }

                with self.assertRaises(ValueError):
                    build_audit_item(**data)

    def test_rejects_text_exceeding_maximum_length(self):
        invalid_values = {
            "departure_id": "d" * 37,
            "action": "A" * 65,
            "actor_sub": "u" * 129,
            "actor_role": "h" * 33,
        }

        for field, value in invalid_values.items():
            with self.subTest(field=field):
                data = {
                    **self.valid_data,
                    field: value,
                }

                with self.assertRaises(ValueError):
                    build_audit_item(**data)

    def test_rejects_invalid_action_format(self):
        invalid_actions = [
            "departure_created",
            "DEPARTURE-CREATED",
            "DEPARTURE CREATED",
            "DEPARTURE.CREATED",
        ]

        for action in invalid_actions:
            with self.subTest(action=action):
                data = {
                    **self.valid_data,
                    "action": action,
                }

                with self.assertRaises(ValueError):
                    build_audit_item(**data)

    def test_rejects_invalid_actor_role(self):
        data = {
            **self.valid_data,
            "actor_role": "guest",
        }

        with self.assertRaises(ValueError):
            build_audit_item(**data)

    def test_rejects_timestamp_without_timezone(self):
        naive_timestamp = datetime(2026, 11, 30, 8, 0, 0)

        data = {
            **self.valid_data,
            "timestamp": naive_timestamp,
        }

        with self.assertRaises(ValueError):
            build_audit_item(**data)

    def test_rejects_non_datetime_timestamp(self):
        data = {
            **self.valid_data,
            "timestamp": "2026-11-30T08:00:00Z",
        }

        with self.assertRaises(ValueError):
            build_audit_item(**data)

    def test_rejects_non_mapping_details(self):
        invalid_details = [
            "invalid",
            ["item"],
            123,
        ]

        for details in invalid_details:
            with self.subTest(details=details):
                with self.assertRaises(ValueError):
                    build_audit_item(
                        **self.valid_data,
                        audit_id="audit-006",
                        details=details,
                    )

    def test_rejects_empty_or_non_string_details_keys(self):
        invalid_details = [
            {"": "value"},
            {"   ": "value"},
            {123: "value"},
        ]

        for details in invalid_details:
            with self.subTest(details=details):
                with self.assertRaises(ValueError):
                    build_audit_item(
                        **self.valid_data,
                        audit_id="audit-007",
                        details=details,
                    )


if __name__ == "__main__":
    unittest.main()
