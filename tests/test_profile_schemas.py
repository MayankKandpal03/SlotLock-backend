import unittest

from pydantic import ValidationError

from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    ResetPasswordRequest,
    TokenResponse,
)
from app.schemas.profile import (
    AccountDeletionRequest,
    ChangeEmailRequest,
    ChangePhoneRequest,
    ProfileUpdateRequest,
)


class ProfileSchemaTests(unittest.TestCase):
    def test_patch_distinguishes_omitted_and_cleared(self):
        self.assertEqual(
            ProfileUpdateRequest(name="  Maya ").model_dump(), {"name": "Maya"}
        )
        self.assertEqual(
            ProfileUpdateRequest(gender=None).model_dump(), {"gender": None}
        )
        for data in (
            {},
            {"name": None},
            {"age": 24},
            {"email": "me@example.org"},
            {"name": " Al "},
        ):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                ProfileUpdateRequest.model_validate(data)

    def test_login_and_recovery_use_registration_identity(self):
        login = LoginRequest(email=" MAYA@example.ORG ", password=" pass ")
        self.assertEqual(login.email, "maya@example.org")
        self.assertEqual(login.password.get_secret_value(), " pass ")
        self.assertEqual(login.model_dump(), {"email": login.email})
        self.assertEqual(
            ForgotPasswordRequest(email=" MAYA@example.ORG ").email, login.email
        )
        token = TokenResponse(access_token="sample")
        self.assertEqual(
            token.model_dump(), {"access_token": "sample", "token_type": "bearer"}
        )

    def test_reset_and_verification_material_stays_private(self):
        reset = {
            "token": "sample",
            "password": "password one",
            "confirm_password": "password one",
        }
        self.assertEqual(ResetPasswordRequest(**reset).model_dump(), {})
        for change in ({"confirm_password": "password two"}, {"token": ""}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                ResetPasswordRequest.model_validate(reset | change)

    def test_contact_changes_and_deletion_require_reauthentication(self):
        for schema, fields in (
            (ChangeEmailRequest, {"email": "maya@example.org"}),
            (ChangePhoneRequest, {"phone_number": "+919876543210"}),
            (AccountDeletionRequest, {}),
        ):
            with self.subTest(schema=schema.__name__):
                with self.assertRaises(ValidationError):
                    schema.model_validate(fields)
                request = schema.model_validate(fields | {"current_password": " pass "})
                self.assertEqual(request.model_dump(), fields)
