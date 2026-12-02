
import unittest

from src.api.authorization import (
    Actor,
    ForbiddenError,
    UnauthenticatedError,
    _parse_roles,
    extract_actor,
    require_any_role,
    require_role,
)


def build_event(claims):
    return {
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": claims,
                }
            }
        }
    }


class TestAuthorization(unittest.TestCase):

    def test_extracts_actor_from_valid_event(self):
        event = build_event({
            "sub": "user-001",
            "cognito:groups": ["hr"],
        })

        actor = extract_actor(event)

        self.assertEqual(actor.sub, "user-001")
        self.assertEqual(actor.roles, frozenset({"hr"}))

    def test_extracts_multiple_roles(self):
        event = build_event({
            "sub": "user-002",
            "cognito:groups": ["hr", "it"],
        })

        actor = extract_actor(event)

        self.assertEqual(actor.roles, frozenset({"hr", "it"}))

    def test_extracts_role_from_string_claim(self):
        event = build_event({
            "sub": "user-003",
            "cognito:groups": "finance",
        })

        actor = extract_actor(event)

        self.assertEqual(actor.roles, frozenset({"finance"}))

    def test_extracts_roles_from_json_string(self):
        event = build_event({
            "sub": "user-004",
            "cognito:groups": '["hr", "it"]',
        })

        actor = extract_actor(event)

        self.assertEqual(actor.roles, frozenset({"hr", "it"}))

    def test_normalizes_subject_and_roles(self):
        event = build_event({
            "sub": " user-005 ",
            "cognito:groups": [" HR "],
        })

        actor = extract_actor(event)

        self.assertEqual(actor.sub, "user-005")
        self.assertEqual(actor.roles, frozenset({"hr"}))

    def test_rejects_event_without_request_context(self):
        with self.assertRaises(UnauthenticatedError):
            extract_actor({})

    def test_rejects_event_without_jwt_claims(self):
        event = {
            "requestContext": {
                "authorizer": {}
            }
        }

        with self.assertRaises(UnauthenticatedError):
            extract_actor(event)

    def test_rejects_missing_subject(self):
        event = build_event({
            "cognito:groups": ["hr"],
        })

        with self.assertRaises(UnauthenticatedError):
            extract_actor(event)

    def test_rejects_user_without_allowed_group(self):
        event = build_event({
            "sub": "user-006",
            "cognito:groups": ["guest"],
        })

        with self.assertRaises(ForbiddenError):
            extract_actor(event)

    def test_rejects_missing_group_claim(self):
        event = build_event({
            "sub": "user-007",
        })

        with self.assertRaises(ForbiddenError):
            extract_actor(event)

    def test_allows_user_with_required_role(self):
        actor = Actor(
            sub="user-008",
            roles=frozenset({"hr", "it"}),
        )

        require_role(actor, "hr")

    def test_rejects_user_without_required_role(self):
        actor = Actor(
            sub="user-009",
            roles=frozenset({"finance"}),
        )

        with self.assertRaises(ForbiddenError):
            require_role(actor, "hr")

    def test_allows_any_matching_role(self):
        actor = Actor(
            sub="user-010",
            roles=frozenset({"it"}),
        )

        require_any_role(actor, {"hr", "it"})

    def test_rejects_when_no_role_matches(self):
        actor = Actor(
            sub="user-011",
            roles=frozenset({"finance"}),
        )

        with self.assertRaises(ForbiddenError):
            require_any_role(actor, {"hr", "it"})

    def test_rejects_invalid_required_role(self):
        actor = Actor(
            sub="user-012",
            roles=frozenset({"hr"}),
        )

        with self.assertRaises(ValueError):
            require_role(actor, "guest")

    def test_parse_roles_accepts_api_gateway_formats(self):
        cases = {
            "[hr it]": {"hr", "it"},
            "[hr]": {"hr"},
            '["hr","it"]': {"hr", "it"},
            "hr": {"hr"},
            "[admin]": set(),
            "": set(),
        }

        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(
                    set(_parse_roles(raw)),
                    expected,
                )

if __name__ == "__main__":
    unittest.main()
