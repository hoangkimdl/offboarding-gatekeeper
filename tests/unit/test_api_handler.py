
import json
import unittest

from unittest.mock import Mock, patch

from src.api.app import lambda_handler
from src.api.departure_service import DepartureConflictError


class TestAPIHandler(unittest.TestCase):

    def setUp(self):
        self.client = Mock()

        client_patcher = patch(
            "src.api.app._get_dynamodb_client",
            return_value=self.client,
        )
        table_patcher = patch(
            "src.api.app._get_table_name",
            return_value="OffboardingWorkflow",
        )

        client_patcher.start()
        table_patcher.start()

        self.addCleanup(client_patcher.stop)
        self.addCleanup(table_patcher.stop)

    def make_event(
        self,
        route,
        roles=None,
        body=None,
        path_parameters=None,
        sub="user-test-001",
    ):
        if roles is None:
            roles = ["hr"]

        event = {
            "routeKey": route,
            "requestContext": {
                "authorizer": {
                    "jwt": {
                        "claims": {
                            "sub": sub,
                            "cognito:groups": roles,
                        }
                    }
                }
            },
            "pathParameters": path_parameters or {},
        }

        if body is not None:
            event["body"] = (
                body if isinstance(body, str)
                else json.dumps(body)
            )

        return event

    def get_payload(self, response):
        return json.loads(response["body"])

    def test_create_departure_returns_201(self):
        body = {
            "employeeId": "EMP-001",
            "employeeName": "Test Employee",
            "department": "IT",
            "lastWorkingDate": "2026-12-15",
        }

        checklist = [{"taskId": "test_task"}]
        result = {"departureId": "dep_test_001"}

        with patch(
            "src.api.app._get_checklist",
            return_value=checklist,
        ), patch(
            "src.api.app.create_departure",
            return_value=result,
        ) as create_mock:

            event = self.make_event(
                "POST /departures",
                body=body,
            )

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 201)
        self.assertEqual(self.get_payload(response), result)

        create_mock.assert_called_once_with(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            employee_id="EMP-001",
            employee_name="Test Employee",
            department="IT",
            last_working_date="2026-12-15",
            job_title=None,
            actor_sub="user-test-001",
            actor_role="hr",
            task_definitions=checklist,
        )

    def test_create_departure_conflict_returns_409(self):
        body = {
            "employeeId": "EMP-001",
            "employeeName": "Test Employee",
            "department": "IT",
            "lastWorkingDate": "2026-12-15",
        }

        with patch(
            "src.api.app._get_checklist",
            return_value=[{"taskId": "test_task"}],
        ), patch(
            "src.api.app.create_departure",
            side_effect=DepartureConflictError("Active departure exists."),
        ):
            response = lambda_handler(
                self.make_event("POST /departures", body=body),
                None,
            )

        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(
            self.get_payload(response)["message"],
            "Active departure exists.",
        )

    def test_get_departure_returns_200(self):
        result = {
            "departure": {
                "departureId": "dep_test_001"
            },
            "tasks": [],
        }

        with patch(
            "src.api.app.get_departure",
            return_value=result,
        ) as get_mock:

            event = self.make_event(
                "GET /departures/{departureId}",
                path_parameters={
                    "departureId": "dep_test_001"
                },
            )

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.get_payload(response), result)

        get_mock.assert_called_once_with(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep_test_001",
        )

    def test_complete_task_returns_200(self):
        result = {
            "departureId": "dep_test_001",
            "taskId": "collect_company_assets",
            "status": "DONE",
        }

        with patch(
            "src.api.app.complete_task",
            return_value=result,
        ) as complete_mock:

            event = self.make_event(
                (
                    "POST /departures/{departureId}/tasks/"
                    "{taskId}/complete"
                ),
                roles=["it"],
                path_parameters={
                    "departureId": "dep_test_001",
                    "taskId": "collect_company_assets",
                },
            )

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.get_payload(response), result)

        complete_mock.assert_called_once_with(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep_test_001",
            task_id="collect_company_assets",
            actor_sub="user-test-001",
            actor_roles=frozenset({"it"}),
        )

    def test_waive_task_returns_200(self):
        result = {
            "departureId": "dep_test_001",
            "taskId": "collect_company_assets",
            "status": "WAIVED",
        }

        with patch(
            "src.api.app.waive_task",
            return_value=result,
        ) as waive_mock:

            event = self.make_event(
                (
                    "POST /departures/{departureId}/tasks/"
                    "{taskId}/waive"
                ),
                roles=["hr"],
                body={"reason": "Task is not applicable."},
                path_parameters={
                    "departureId": "dep_test_001",
                    "taskId": "collect_company_assets",
                },
            )

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.get_payload(response), result)

        waive_mock.assert_called_once_with(
            dynamodb_client=self.client,
            table_name="OffboardingWorkflow",
            departure_id="dep_test_001",
            task_id="collect_company_assets",
            actor_sub="user-test-001",
            actor_roles=frozenset({"hr"}),
            reason="Task is not applicable.",
        )

    def test_rejects_missing_jwt_claims(self):
        event = {
            "routeKey": "GET /departures/{departureId}",
            "pathParameters": {
                "departureId": "dep_test_001"
            },
        }

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 401)

    def test_rejects_user_without_allowed_group(self):
        event = self.make_event(
            "GET /departures/{departureId}",
            roles=["guest"],
            path_parameters={
                "departureId": "dep_test_001"
            },
        )

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 403)

    def test_non_hr_cannot_create_departure(self):
        event = self.make_event(
            "POST /departures",
            roles=["it"],
            body={
                "employeeId": "EMP-001",
                "employeeName": "Test Employee",
                "department": "IT",
                "lastWorkingDate": "2026-12-15",
            },
        )

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 403)

    def test_non_hr_cannot_waive_task(self):
        with patch(
            "src.api.app.waive_task"
        ) as waive_mock:

            event = self.make_event(
                (
                    "POST /departures/{departureId}/tasks/"
                    "{taskId}/waive"
                ),
                roles=["it"],
                body={"reason": "Test reason"},
                path_parameters={
                    "departureId": "dep_test_001",
                    "taskId": "collect_company_assets",
                },
            )

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 403)
        waive_mock.assert_not_called()

    def test_rejects_invalid_json_body(self):
        event = self.make_event(
            "POST /departures",
            body="{invalid-json",
        )

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 400)

    def test_rejects_unexpected_create_fields(self):
        event = self.make_event(
            "POST /departures",
            body={
                "employeeId": "EMP-001",
                "employeeName": "Test Employee",
                "department": "IT",
                "lastWorkingDate": "2026-12-15",
                "actorRole": "hr",
            },
        )

        with patch(
            "src.api.app.create_departure"
        ) as create_mock:

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 400)
        create_mock.assert_not_called()

    def test_waive_requires_reason(self):
        event = self.make_event(
            (
                "POST /departures/{departureId}/tasks/"
                "{taskId}/waive"
            ),
            roles=["hr"],
            body={},
            path_parameters={
                "departureId": "dep_test_001",
                "taskId": "collect_company_assets",
            },
        )

        with patch(
            "src.api.app.waive_task"
        ) as waive_mock:

            response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 400)
        waive_mock.assert_not_called()

    def test_rejects_missing_departure_id(self):
        event = self.make_event(
            "GET /departures/{departureId}",
        )

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 400)

    def test_returns_404_for_unknown_route(self):
        event = self.make_event(
            "GET /unknown",
        )

        response = lambda_handler(event, None)

        self.assertEqual(response["statusCode"], 404)


if __name__ == "__main__":
    unittest.main()
