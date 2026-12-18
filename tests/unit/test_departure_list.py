import json
import unittest
from unittest.mock import Mock, patch

from boto3.dynamodb.types import TypeSerializer

from src.api.app import lambda_handler
from src.api.departure_service import list_departures


serializer = TypeSerializer()


def serialize_item(item):
    return {
        key: serializer.serialize(value)
        for key, value in item.items()
    }


class TestDepartureListService(unittest.TestCase):

    def setUp(self):
        self.client = Mock()
        self.meta = {
            "PK": "DEP#dep-001",
            "SK": "META",
            "entityType": "DEPARTURE",
            "departureId": "dep-001",
            "employeeId": "EMP-001",
            "employeeName": "Test Employee",
            "department": "Engineering",
            "jobTitle": "Engineer",
            "lastWorkingDate": "2027-01-15",
            "status": "OPEN",
            "totalTasks": 8,
            "openCount": 8,
            "createdAt": "2026-12-12T17:31:37Z",
            "updatedAt": "2026-12-12T17:31:37Z",
        }

    def test_lists_departure_meta_records(self):
        self.client.scan.return_value = {
            "Items": [serialize_item(self.meta)],
        }

        result = list_departures(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            page_size=50,
        )

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["items"][0]["departureId"], "dep-001")
        self.assertFalse(result["hasMore"])
        self.assertIsNone(result["nextToken"])

        scan_args = self.client.scan.call_args.kwargs
        self.assertEqual(scan_args["Limit"], 50)
        self.assertIn("FilterExpression", scan_args)
        self.assertIn("ProjectionExpression", scan_args)

    def test_returns_and_uses_pagination_token(self):
        last_key = {
            "PK": {"S": "DEP#dep-001"},
            "SK": {"S": "META"},
        }

        self.client.scan.return_value = {
            "Items": [serialize_item(self.meta)],
            "LastEvaluatedKey": last_key,
        }

        first_page = list_departures(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            page_size=1,
        )

        self.assertTrue(first_page["hasMore"])
        self.assertTrue(first_page["nextToken"])

        self.client.scan.return_value = {"Items": []}

        list_departures(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            page_size=1,
            next_token=first_page["nextToken"],
        )

        self.assertEqual(
            self.client.scan.call_args.kwargs["ExclusiveStartKey"],
            last_key,
        )

    def test_rejects_invalid_page_size(self):
        with self.assertRaises(ValueError):
            list_departures(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                page_size=101,
            )

        self.client.scan.assert_not_called()

    def test_rejects_invalid_token(self):
        with self.assertRaises(ValueError):
            list_departures(
                dynamodb_client=self.client,
                table_name="OffboardingWorkflow",
                next_token="not-a-valid-token",
            )

        self.client.scan.assert_not_called()


class TestDepartureListAPI(unittest.TestCase):

    def make_event(self, roles, query_params=None):
        return {
            "routeKey": "GET /departures",
            "queryStringParameters": query_params or {},
            "requestContext": {
                "authorizer": {
                    "jwt": {
                        "claims": {
                            "sub": "test-user",
                            "cognito:groups": roles,
                        }
                    }
                }
            },
        }

    def payload(self, response):
        return json.loads(response["body"])

    def test_hr_can_list_departures(self):
        expected = {
            "items": [{
                "departureId": "dep-001",
                "employeeName": "Test Employee",
            }],
            "count": 1,
            "nextToken": None,
            "hasMore": False,
        }

        mock_client = Mock()

        with patch(
            "src.api.app._get_dynamodb_client",
            return_value=mock_client,
        ), patch(
            "src.api.app._get_table_name",
            return_value="OffboardingWorkflow",
        ), patch(
            "src.api.app.list_departures",
            return_value=expected,
        ) as list_mock:

            response = lambda_handler(
                self.make_event(["hr"], {"pageSize": "25"}),
                None,
            )

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.payload(response), expected)

        list_mock.assert_called_once_with(
            dynamodb_client=mock_client,
            table_name="OffboardingWorkflow",
            page_size=25,
            next_token=None,
        )

    def test_it_cannot_list_all_departures(self):
        with patch(
            "src.api.app._get_dynamodb_client"
        ) as client_mock, patch(
            "src.api.app.list_departures"
        ) as list_mock:

            response = lambda_handler(
                self.make_event(["it"]),
                None,
            )

        self.assertEqual(response["statusCode"], 403)
        client_mock.assert_not_called()
        list_mock.assert_not_called()

    def test_rejects_invalid_page_size(self):
        with patch(
            "src.api.app._get_dynamodb_client",
            return_value=Mock(),
        ), patch(
            "src.api.app._get_table_name",
            return_value="OffboardingWorkflow",
        ), patch(
            "src.api.app.list_departures"
        ) as list_mock:

            response = lambda_handler(
                self.make_event(["hr"], {"pageSize": "500"}),
                None,
            )

        self.assertEqual(response["statusCode"], 400)
        list_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
