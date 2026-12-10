import unittest
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from app.schemas.common import IdempotencyKey, PageQuery, ProblemResponse


class CommonSchemaTests(unittest.TestCase):
    def test_idempotency_header_accepts_bounded_opaque_keys(self):
        adapter = TypeAdapter(IdempotencyKey)
        self.assertEqual(adapter.validate_python("checkout-123"), "checkout-123")
        for value in ("", " " * 3, "x\ny", "x" * 129):
            with self.assertRaises(ValidationError):
                adapter.validate_python(value)

    def test_pages_bound_client_queries(self):
        self.assertEqual(PageQuery(limit="100").limit, 100)
        for fields in (
            {"limit": 0},
            {"limit": 101},
            {"cursor": ""},
            {"cursor": "a" * 513},
        ):
            with self.assertRaises(ValidationError):
                PageQuery.model_validate(fields)

    def test_problem_response_emits_only_safe_field_metadata(self):
        problem = ProblemResponse(
            type="about:blank",
            title="Validation error",
            status=422,
            detail="Invalid request",
            request_id=uuid4(),
            errors=[
                {"field": "password", "message": "Invalid length", "input": "private"}
            ],
        )
        self.assertEqual(
            problem.model_dump()["errors"],
            [{"field": "password", "message": "Invalid length"}],
        )
