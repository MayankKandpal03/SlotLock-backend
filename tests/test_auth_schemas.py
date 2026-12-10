import json
import unittest
from types import SimpleNamespace

from pydantic import ValidationError
from src.app.schemas.auth import RegisterRequest, UserResponse


class RegistrationSchemaTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "name": "Maya Rao",
            "age": 25,
            "email": "maya@example.org",
            "phone_number": "+919876543210",
            "password": " a sample passphrase ",
            "confirm_password": " a sample passphrase ",
        }

    def test_signup_normalizes_contacts_and_preserves_password(self):
        self.payload.update(
            name="  Maya Rao  ",
            email=" MAYA@Example.ORG ",
            phone_number=" +919876543210 ",
        )
        request = RegisterRequest.model_validate_json(json.dumps(self.payload))

        self.assertEqual(request.name, "Maya Rao")
        self.assertEqual(request.email, "maya@example.org")
        self.assertEqual(request.phone_number, "+919876543210")
        self.assertIsNone(request.gender)
        self.assertEqual(request.password.get_secret_value(), self.payload["password"])

    def test_accepts_field_boundaries(self):
        for age, name_length, password_length in ((1, 3, 8), (120, 50, 128)):
            with self.subTest(
                age=age, name_length=name_length, password_length=password_length
            ):
                password = "p" * password_length
                payload = self.payload.copy()
                payload.update(
                    age=age,
                    name="a" * name_length,
                    gender="g" * 50,
                    password=password,
                    confirm_password=password,
                )
                request = RegisterRequest.model_validate(payload)
                self.assertEqual(request.age, age)
                self.assertEqual(request.gender, "g" * 50)

    def test_requires_every_signup_field_except_gender(self):
        for field in self.payload:
            with self.subTest(field=field):
                incomplete = self.payload.copy()
                del incomplete[field]
                with self.assertRaises(ValidationError) as raised:
                    RegisterRequest.model_validate(incomplete)
                self.assertEqual(raised.exception.errors()[0]["loc"], (field,))

    def test_rejects_invalid_profile_fields(self):
        invalid = {
            "name": ["\t\u00a0 ", " Al ", "a" * 51, "Ma\x00ya"],
            "age": [0, 121, True, "25", 25.0],
            "email": ["missing-domain", "a" * 64 + "@" + ("b" * 63 + ".") * 3 + "org"],
            "phone_number": ["9876543210", "+0123456789", "+91abc", "+" + "1" * 16],
            "gender": ["g" * 51, "x\x00y"],
        }
        for field, values in invalid.items():
            for value in values:
                with (
                    self.subTest(field=field, value=value),
                    self.assertRaises(ValidationError),
                ):
                    RegisterRequest.model_validate(self.payload | {field: value})

    def test_rejects_passwords_outside_length_limits_even_when_they_match(self):
        for length in (7, 129):
            password = "p" * length
            with self.subTest(length=length), self.assertRaises(ValidationError):
                RegisterRequest.model_validate(
                    self.payload
                    | {
                        "password": password,
                        "confirm_password": password,
                    }
                )

    def test_confirmation_must_match_exactly_and_error_text_hides_input(self):
        confirmation = self.payload["password"].strip()
        with self.assertRaises(ValidationError) as raised:
            RegisterRequest.model_validate(
                self.payload | {"confirm_password": confirmation}
            )
        self.assertEqual(raised.exception.errors()[0]["loc"], ("confirm_password",))
        self.assertNotIn(confirmation, str(raised.exception))

    def test_rejects_server_owned_and_unknown_fields(self):
        for field in ("role", "status", "password_hash", "unexpected"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                RegisterRequest.model_validate(
                    self.payload | {field: "client-supplied"}
                )

    def test_request_serialization_excludes_both_password_fields(self):
        request = RegisterRequest.model_validate(self.payload)
        fields = {"name", "age", "email", "phone_number", "gender"}
        self.assertEqual(set(request.model_dump()), fields)
        self.assertEqual(set(json.loads(request.model_dump_json())), fields)
        self.assertNotIn(self.payload["password"], repr(request))

    def test_user_response_exposes_only_signup_response_fields(self):
        user = SimpleNamespace(
            id=7,
            name="Maya Rao",
            age=25,
            email="maya@example.org",
            phone_number="+919876543210",
            gender=None,
            password_hash="private",
            status="active",
        )
        response = UserResponse.model_validate(user)
        self.assertEqual(
            json.loads(response.model_dump_json()),
            {
                "id": 7,
                "name": "Maya Rao",
                "age": 25,
                "email": "maya@example.org",
            },
        )
