
from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
from typing import Any, Mapping

import boto3

from .authorization import (
    ForbiddenError,
    UnauthenticatedError,
    extract_actor,
    require_role,
)

from .departure_service import (
    DepartureConflictError,
    DepartureNotFoundError,
    create_departure,
    get_departure,
)

from .task_service import (
    TaskConflictError,
    TaskForbiddenError,
    TaskNotFoundError,
    complete_task,
    load_checklist,
    waive_task,
)


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Reuse the DynamoDB client across Lambda invocations.
_DYNAMODB_CLIENT = None

# Supported API Gateway HTTP API routes.
SUPPORTED_ROUTES = {
    "POST /departures",
    "GET /departures/{departureId}",
    "POST /departures/{departureId}/tasks/{taskId}/complete",
    "POST /departures/{departureId}/tasks/{taskId}/waive",
}


def _get_dynamodb_client() -> Any:
    """Create the DynamoDB client once and reuse it."""

    global _DYNAMODB_CLIENT

    if _DYNAMODB_CLIENT is None:
        _DYNAMODB_CLIENT = boto3.client("dynamodb")

    return _DYNAMODB_CLIENT


def _get_table_name() -> str:
    """Read the DynamoDB table name from Lambda environment variables."""

    table_name = os.environ.get("TABLE_NAME", "").strip()

    if not table_name:
        raise RuntimeError("TABLE_NAME environment variable is missing.")

    return table_name


def _get_checklist() -> list[dict[str, Any]]:
    """Load the project checklist from its bundled JSON file."""

    default_path = (
        Path(__file__).resolve().parents[2]
        / "templates"
        / "offboarding-checklist.json"
    )

    checklist_path = Path(
        os.environ.get("CHECKLIST_PATH", str(default_path))
    )

    return load_checklist(checklist_path)


def _response(
    status_code: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Build an API Gateway HTTP API response."""

    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json; charset=utf-8",
        },
        "body": json.dumps(
            payload,
            ensure_ascii=False,
        ),
    }


def _parse_body(event: Mapping[str, Any]) -> dict[str, Any]:
    """Parse a JSON request body."""

    raw_body = event.get("body")

    if raw_body is None or raw_body == "":
        return {}

    if isinstance(raw_body, dict):
        return raw_body

    if not isinstance(raw_body, str):
        raise ValueError("Request body must be valid JSON.")

    if event.get("isBase64Encoded") is True:
        try:
            raw_body = base64.b64decode(
                raw_body,
                validate=True,
            ).decode("utf-8")
        except Exception as exc:
            raise ValueError("Invalid Base64 request body.") from exc

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise ValueError("Request body contains invalid JSON.") from exc

    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object.")

    return payload


def _get_route_key(event: Mapping[str, Any]) -> str | None:
    """Read the route key from an API Gateway HTTP API event."""

    route_key = event.get("routeKey")

    if isinstance(route_key, str):
        return route_key

    request_context = event.get("requestContext") or {}

    if isinstance(request_context, Mapping):
        route_key = request_context.get("routeKey")

        if isinstance(route_key, str):
            return route_key

    return None


def _get_path_parameter(
    event: Mapping[str, Any],
    name: str,
) -> str:
    """Read and validate an API Gateway path parameter."""

    parameters = event.get("pathParameters") or {}

    if not isinstance(parameters, Mapping):
        raise ValueError("Invalid path parameters.")

    value = parameters.get(name)

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid path parameter: {name}.")

    return value.strip()


def _handle_create_departure(
    *,
    event: Mapping[str, Any],
    actor: Any,
    dynamodb_client: Any,
    table_name: str,
) -> dict[str, Any]:
    """Create a departure. HR access is required."""

    require_role(actor, "hr")

    body = _parse_body(event)

    allowed_fields = {
        "employeeId",
        "employeeName",
        "department",
        "lastWorkingDate",
        "jobTitle",
    }

    unknown_fields = set(body) - allowed_fields

    if unknown_fields:
        raise ValueError("Request contains unsupported fields.")

    required_fields = (
        "employeeId",
        "employeeName",
        "department",
        "lastWorkingDate",
    )

    missing_fields = [
        field for field in required_fields
        if field not in body
    ]

    if missing_fields:
        raise ValueError(
            "Missing required fields: "
            + ", ".join(missing_fields)
        )

    task_definitions = _get_checklist()

    result = create_departure(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        employee_id=body["employeeId"],
        employee_name=body["employeeName"],
        department=body["department"],
        last_working_date=body["lastWorkingDate"],
        job_title=body.get("jobTitle"),
        actor_sub=actor.sub,
        actor_role="hr",
        task_definitions=task_definitions,
    )

    return _response(201, result)


def _handle_get_departure(
    *,
    event: Mapping[str, Any],
    dynamodb_client: Any,
    table_name: str,
) -> dict[str, Any]:
    """Read a departure and its task checklist."""

    departure_id = _get_path_parameter(event, "departureId")

    result = get_departure(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        departure_id=departure_id,
    )

    return _response(200, result)


def _handle_complete_task(
    *,
    event: Mapping[str, Any],
    actor: Any,
    dynamodb_client: Any,
    table_name: str,
) -> dict[str, Any]:
    """Complete a task using the authenticated user's role."""

    departure_id = _get_path_parameter(event, "departureId")
    task_id = _get_path_parameter(event, "taskId")

    result = complete_task(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        departure_id=departure_id,
        task_id=task_id,
        actor_sub=actor.sub,
        actor_roles=actor.roles,
    )

    return _response(200, result)


def _handle_waive_task(
    *,
    event: Mapping[str, Any],
    actor: Any,
    dynamodb_client: Any,
    table_name: str,
) -> dict[str, Any]:
    """Waive a task. Only HR can perform this operation."""

    require_role(actor, "hr")

    departure_id = _get_path_parameter(event, "departureId")
    task_id = _get_path_parameter(event, "taskId")

    body = _parse_body(event)

    if set(body) != {"reason"}:
        raise ValueError(
            "Request body must contain only the reason field."
        )

    result = waive_task(
        dynamodb_client=dynamodb_client,
        table_name=table_name,
        departure_id=departure_id,
        task_id=task_id,
        actor_sub=actor.sub,
        actor_roles=actor.roles,
        reason=body["reason"],
    )

    return _response(200, result)


def lambda_handler(
    event: dict[str, Any],
    context: Any,
) -> dict[str, Any]:
    """
    Main AWS Lambda handler for the Offboarding Gatekeeper API.

    API Gateway JWT Authorizer validates the token.
    This handler extracts the authenticated actor and
    applies application-level role authorization.
    """

    try:
        if not isinstance(event, Mapping):
            raise ValueError("Invalid API Gateway event.")

        route_key = _get_route_key(event)

        if route_key not in SUPPORTED_ROUTES:
            return _response(
                404,
                {"message": "API route not found."},
            )

        # Extract identity exclusively from validated JWT claims.
        actor = extract_actor(event)

        # Enforce HR permissions before initializing AWS dependencies.
        hr_only_routes = {
        "POST /departures",
        "POST /departures/{departureId}/tasks/{taskId}/waive",
        }

        if route_key in hr_only_routes:
            require_role(actor, "hr")

        # Create shared dependencies after authentication.
        dynamodb_client = _get_dynamodb_client()
        table_name = _get_table_name()

        if route_key == "POST /departures":
            return _handle_create_departure(
                event=event,
                actor=actor,
                dynamodb_client=dynamodb_client,
                table_name=table_name,
            )

        if route_key == "GET /departures/{departureId}":
            return _handle_get_departure(
                event=event,
                dynamodb_client=dynamodb_client,
                table_name=table_name,
            )

        if route_key == (
            "POST /departures/{departureId}/tasks/{taskId}/complete"
        ):
            return _handle_complete_task(
                event=event,
                actor=actor,
                dynamodb_client=dynamodb_client,
                table_name=table_name,
            )

        if route_key == (
            "POST /departures/{departureId}/tasks/{taskId}/waive"
        ):
            return _handle_waive_task(
                event=event,
                actor=actor,
                dynamodb_client=dynamodb_client,
                table_name=table_name,
            )

        return _response(
            404,
            {"message": "API route not found."},
        )

    except UnauthenticatedError as exc:
        return _response(
            401,
            {"message": str(exc)},
        )

    except (ForbiddenError, TaskForbiddenError) as exc:
        return _response(
            403,
            {"message": str(exc)},
        )

    except (DepartureNotFoundError, TaskNotFoundError) as exc:
        return _response(
            404,
            {"message": str(exc)},
        )

    except (DepartureConflictError, TaskConflictError) as exc:
        return _response(
            409,
            {"message": str(exc)},
        )

    except ValueError as exc:
        return _response(
            400,
            {"message": str(exc)},
        )

    except Exception:
        logger.exception("Unexpected error while handling API request.")

        return _response(
            500,
            {"message": "Internal server error."},
        )
