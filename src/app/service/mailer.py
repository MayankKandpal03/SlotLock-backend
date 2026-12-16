import asyncio
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode

from ..core import settings
from ..core.errors import UnavailableError


def _send_email(message: EmailMessage) -> None:
    with smtplib.SMTP(
        settings.SMTP_HOST, settings.SMTP_PORT, timeout=settings.SMTP_TIMEOUT_SECONDS
    ) as smtp:
        if settings.SMTP_STARTTLS:
            smtp.starttls(context=ssl.create_default_context())
        if settings.SMTP_USER:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD.get_secret_value())
        smtp.send_message(message)


async def send_reset_email(email: str, token: str) -> None:
    if not settings.SMTP_HOST or not settings.APP_URL:
        raise UnavailableError()
    base_url = str(settings.APP_URL).rstrip("/")
    query = urlencode({"token": token})
    url = f"{base_url}/reset-password?{query}"
    message = EmailMessage()
    message["From"] = settings.SMTP_FROM
    message["To"] = email
    message["Subject"] = "Reset your SlotLock password"
    message.set_content(
        f"Use this link within 15 minutes to reset your password:\n\n{url}\n\n"
        "If you did not request this change, you can ignore this email."
    )
    try:
        await asyncio.to_thread(_send_email, message)
    except OSError as exc:
        raise UnavailableError() from exc
