"""Outgoing email over SMTP (settings.SMTP_*). Without SMTP_HOST, development writes the message to the log
instead, so the reset flow can be tried locally; uat and production never do that."""
import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings

log = logging.getLogger("lrrms.mail")


def send_email(to: str, subject: str, text: str) -> None:
    if not settings.SMTP_HOST:
        if settings.is_development:
            log.warning("SMTP_HOST not set (development): email to %s not sent.\nSubject: %s\n\n%s", to, subject, text)
            return
        raise RuntimeError("SMTP_HOST is not configured")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = to
    msg.set_content(text)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
        if settings.SMTP_STARTTLS:
            smtp.starttls()
        if settings.SMTP_USER:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        smtp.send_message(msg)
