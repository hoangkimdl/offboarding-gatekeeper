
import unittest
from unittest.mock import Mock

from boto3.dynamodb.types import TypeSerializer

from src.api.departure_service import (
    DepartureNotFoundError,
    get_departure,
)


_serializer = TypeSerializer()


def serialize_item(item):
    return {
        key: _serializer.serialize(value)
        for key, value in item.items()
    }


class TestDepartureReadService(unittest.TestCase):

    def setUp(self):
        self.client = Mock()

        self.meta = {
            "PK": "DEP#dep-001",
            "SK": "META",
            "entityType": "DEPARTURE",
            "departureId": "dep-001",
            "employeeId": "emp-001",
            "employeeName": "Nguyen Van A",
            "department": "IT",
            "status": "OPEN",
            "totalTasks": 8,
            "openCount": 8,
        }

    def make_task(self, task_id, due_at):
        return {
            "PK": "DEP#dep-001",
            "SK": f"TASK#{task_id}",
            "entityType": "TASK",
            "departureId": "dep-001",
            "taskId": task_id,
            "title": task_id,
            "ownerRole": "it",
            "status": "OPEN",
            "dueAt": due_at,
            "dueOffsetDays": 0,
        }

    def test_reads_departure_and_tasks(self):
        task_later = self.make_task(
            "task-later",
            "2026-12-02T01:00:00Z",
        )
        task_earlier = self.make_task(
            "task-earlier",
            "2026-12-01T01:00:00Z",
        )

        self.client.get_item.return_value = {
            "Item": serialize_item(self.meta),
        }

        self.client.query.return_value = {
            "Items": [
                serialize_item(task_later),
                serialize_item(task_earlier),
            ],
        }

        result = get_departure(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep-001",
        )

        self.assertEqual(
            result["departure"]["departureId"],
            "dep-001",
        )

        self.assertEqual(
            result["departure"]["totalTasks"],
            8,
        )

        self.assertIsInstance(
            result["departure"]["totalTasks"],
            int,
        )

        self.assertEqual(
            [
                task["taskId"]
                for task in result["tasks"]
            ],
            [
                "task-earlier",
                "task-later",
            ],
        )

    def test_reads_meta_with_strong_consistency(self):
        self.client.get_item.return_value = {
            "Item": serialize_item(self.meta),
        }
        self.client.query.return_value = {"Items": []}

        get_departure(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep-001",
        )

        self.client.get_item.assert_called_once_with(
            TableName="OffboardingWorkflow",
            Key={
                "PK": {"S": "DEP#dep-001"},
                "SK": {"S": "META"},
            },
            ConsistentRead=True,
        )

    def test_queries_only_task_records(self):
        self.client.get_item.return_value = {
            "Item": serialize_item(self.meta),
        }
        self.client.query.return_value = {"Items": []}

        get_departure(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep-001",
        )

        query_args = self.client.query.call_args.kwargs

        self.assertEqual(
            query_args["ExpressionAttributeValues"][":task_prefix"],
            {"S": "TASK#"},
        )

        self.assertTrue(query_args["ConsistentRead"])

    def test_handles_query_pagination(self):
        task_one = self.make_task(
            "task-one",
            "2026-12-01T01:00:00Z",
        )
        task_two = self.make_task(
            "task-two",
            "2026-12-02T01:00:00Z",
        )

        last_key = {
            "PK": {"S": "DEP#dep-001"},
            "SK": {"S": "TASK#task-one"},
        }

        self.client.get_item.return_value = {
            "Item": serialize_item(self.meta),
        }

        self.client.query.side_effect = [
            {
                "Items": [serialize_item(task_one)],
                "LastEvaluatedKey": last_key,
            },
            {
                "Items": [serialize_item(task_two)],
            },
        ]

        result = get_departure(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep-001",
        )

        self.assertEqual(
            self.client.query.call_count,
            2,
        )

        second_query = self.client.query.call_args_list[1].kwargs

        self.assertEqual(
            second_query["ExclusiveStartKey"],
            last_key,
        )

        self.assertEqual(
            len(result["tasks"]),
            2,
        )

    def test_raises_when_departure_does_not_exist(self):
        self.client.get_item.return_value = {}

        with self.assertRaises(DepartureNotFoundError):
            get_departure(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                departure_id="dep-001",
            )

        self.client.query.assert_not_called()

    def test_returns_empty_tasks_when_no_task_records_exist(self):
        self.client.get_item.return_value = {
            "Item": serialize_item(self.meta),
        }
        self.client.query.return_value = {"Items": []}

        result = get_departure(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep-001",
        )

        self.assertEqual(result["tasks"], [])


if __name__ == "__main__":
    unittest.main()
