
from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any


ALLOWED_ROLES = frozenset({
    "hr",
    "it",
    "finance",
})


class UnauthenticatedError(Exception):
    """Raised when JWT authorizer claims are missing or invalid."""


class ForbiddenError(Exception):
    """Raised when an authenticated user lacks the required role."""


@dataclass(frozen=True)
class Actor:
    """Authenticated user information extracted from API Gateway."""

    sub: str
    roles: frozenset[str]


def _extract_claims(event: Mapping[str, Any]) -> Mapping[str, Any]:
    """Extract JWT claims from an API Gateway HTTP API event."""

    if not isinstance(event, Mapping):
        raise UnauthenticatedError("Invalid API Gateway event.")

    request_context = event.get("requestContext")
    if not isinstance(request_context, Mapping):
        raise UnauthenticatedError("Missing request context.")

    authorizer = request_context.get("authorizer")
    if not isinstance(authorizer, Mapping):
        raise UnauthenticatedError("Missing authorizer information.")

    jwt = authorizer.get("jwt")
    if not isinstance(jwt, Mapping):
        raise UnauthenticatedError("Missing JWT authorizer information.")

    claims = jwt.get("claims")
    if not isinstance(claims, Mapping):
        raise UnauthenticatedError("Missing JWT claims.")

    return claims


def _parse_roles(value: Any) -> frozenset[str]:
    """Parse Cognito groups from supported API Gateway claim formats."""

    if isinstance(value, str):
        text = value.strip()

        if not text:
            return frozenset()

        if text.startswith("["):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                value = [
                    part
                    for part in re.split(
                        r"[\s,]+",
                        text.strip("[]"),
                    )
                    if part
                ]
        else:
            value = [
                part
                for part in re.split(r"[\s,]+", text)
                if part
            ]

    if not isinstance(value, (list, tuple, set, frozenset)):
        return frozenset()

    return frozenset(
        role.strip().lower()
        for role in value
        if (
            isinstance(role, str)
            and role.strip()
            and role.strip().lower() in ALLOWED_ROLES
        )
    )


def extract_actor(event: Mapping[str, Any]) -> Actor:
    """
    Extract the authenticated actor from API Gateway JWT claims.

    API Gateway is responsible for validating the JWT signature,
    issuer, expiry and configured audience.
    """

    claims = _extract_claims(event)

    subject = claims.get("sub")

    if not isinstance(subject, str) or not subject.strip():
        raise UnauthenticatedError("Missing or invalid user subject.")

    roles = _parse_roles(claims.get("cognito:groups"))

    if not roles:
        raise ForbiddenError(
            "User does not belong to an allowed Cognito group."
        )

    return Actor(
        sub=subject.strip(),
        roles=roles,
    )


def require_role(
    actor: Actor,
    required_role: str,
) -> None:
    """Require the actor to belong to a specific business role."""

    if not isinstance(actor, Actor):
        raise TypeError("actor must be an Actor instance.")

    if (
        not isinstance(required_role, str)
        or required_role.lower() not in ALLOWED_ROLES
    ):
        raise ValueError("Invalid required role.")

    normalized_role = required_role.lower()

    if normalized_role not in actor.roles:
        raise ForbiddenError(
            f"User does not have the required role: {normalized_role}."
        )


def require_any_role(
    actor: Actor,
    required_roles: Collection[str],
) -> None:
    """Require the actor to belong to at least one specified role."""

    if not isinstance(actor, Actor):
        raise TypeError("actor must be an Actor instance.")

    normalized_roles = {
        role.lower()
        for role in required_roles
        if isinstance(role, str)
    }

    if not normalized_roles or not normalized_roles.issubset(ALLOWED_ROLES):
        raise ValueError("Invalid required roles.")

    if not actor.roles.intersection(normalized_roles):
        raise ForbiddenError("User does not have a permitted role.")
