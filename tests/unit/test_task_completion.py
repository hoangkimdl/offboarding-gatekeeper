import unittest

from src.api.task_service import (
    TaskForbiddenError,
    _authorize_task_owner,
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


if __name__ == "__main__":
    unittest.main()