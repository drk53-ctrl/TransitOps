import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from http.client import HTTPException, HTTPSConnection

from backend.config import get_smtp_settings


class EmailConfigurationError(RuntimeError):
    """Raised when required email settings are missing or invalid."""


class EmailDeliveryError(RuntimeError):
    """Raised when the email provider cannot send a message."""


def send_otp_email(to_email: str, otp_code: str, expire_minutes: int = 10) -> None:
    """Send a password reset code through the configured email provider."""
    text_body = (
        f"Hello,\n\n"
        f"You requested a password reset for your TransitOps account.\n\n"
        f"Your One-Time Password (OTP) is: {otp_code}\n\n"
        f"This code will expire in {expire_minutes} minutes.\n"
        f"If you did not request a password reset, please ignore this email.\n\n"
        f"— TransitOps Fleet Platform"
    )
    html_body = f"""\
<!DOCTYPE html>
<html>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; background: #f1f5f9; padding: 24px; color: #1e293b;">
  <div style="max-width: 480px; margin: 0 auto; background: #ffffff; border-radius: 10px; padding: 28px; box-shadow: 0 2px 8px rgba(15,23,42,0.08);">
    <h2 style="margin: 0 0 8px; color: #0f172a;">TransitOps Password Reset</h2>
    <p style="margin: 0 0 18px; color: #475569; font-size: 14px;">
      Use the One-Time Password (OTP) below to reset your TransitOps account password.
    </p>
    <div style="background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 16px; text-align: center; margin: 18px 0;">
      <span style="font-size: 28px; font-weight: 700; letter-spacing: 6px; color: #2563eb;">{otp_code}</span>
    </div>
    <p style="margin: 0 0 10px; font-size: 13px; color: #475569;">
      This OTP expires in <strong>{expire_minutes} minutes</strong>.
    </p>
    <p style="margin: 0; font-size: 12px; color: #64748b;">
      If you did not request a password reset, you can safely ignore this email.
    </p>
  </div>
</body>
</html>
"""
    subject = "TransitOps Password Reset OTP"
    provider = os.getenv("OTP_EMAIL_PROVIDER", "smtp").strip().lower()
    if provider == "resend":
        _send_with_resend(to_email, subject, text_body, html_body)
        return
    if provider != "smtp":
        raise EmailConfigurationError("Set OTP_EMAIL_PROVIDER to smtp or resend.")

    _send_with_smtp(to_email, subject, text_body, html_body)


def _extract_resend_error(raw_body: bytes) -> str:
    if not raw_body:
        return ""
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            detail = parsed.get("message") or parsed.get("error") or parsed.get("name")
            if detail:
                return str(detail)[:300]
    except (ValueError, TypeError):
        pass
    return text[:300]


def _send_with_resend(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    api_key = os.getenv("RESEND_API_KEY", "").strip()
    sender = os.getenv("RESEND_FROM_EMAIL", "").strip()
    if not api_key or not sender:
        raise EmailConfigurationError("Set RESEND_API_KEY and RESEND_FROM_EMAIL in the backend environment.")

    payload = json.dumps({"from": sender, "to": [to_email], "subject": subject, "text": text_body, "html": html_body})
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": "TransitOps"}
    connection = HTTPSConnection("api.resend.com", timeout=15)
    try:
        connection.request("POST", "/emails", body=payload, headers=headers)
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                raw_body = response.read()
                detail = _extract_resend_error(raw_body)
                suffix = f": {detail}" if detail else "."
                raise EmailDeliveryError(f"Resend rejected the OTP message (HTTP {response.status}){suffix}")
    except (HTTPException, OSError) as exc:
        raise EmailDeliveryError(f"Resend connection failed ({type(exc).__name__}).") from None
    finally:
        connection.close()


def _send_with_smtp(to_email: str, subject: str, text_body: str, html_body: str) -> None:
    cfg = get_smtp_settings()
    if not cfg["username"] or not cfg["password"]:
        raise EmailConfigurationError("Set SMTP_USERNAME and SMTP_PASSWORD in the backend environment.")
    if not (cfg["use_ssl"] or cfg["use_tls"]):
        raise EmailConfigurationError("Enable SMTP_USE_SSL or SMTP_USE_TLS for authenticated SMTP.")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((cfg["from_name"], cfg["from_email"]))
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    tls_context = ssl.create_default_context()
    try:
        if cfg["use_ssl"]:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=tls_context, timeout=15) as server:
                server.login(cfg["username"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
                server.ehlo()
                server.starttls(context=tls_context)
                server.ehlo()
                server.login(cfg["username"], cfg["password"])
                server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise EmailDeliveryError("SMTP authentication failed. Check the SMTP credentials in the backend environment.") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailDeliveryError(f"SMTP delivery failed ({type(exc).__name__}).") from None
