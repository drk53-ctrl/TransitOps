import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy import case
from sqlalchemy.orm import Session

from backend.auth import SECRET_KEY, hash_password, validate_password_strength
from backend.config import get_otp_settings
from backend.model import PasswordResetOTP, User
from backend.services.email_service import EmailConfigurationError, EmailDeliveryError, send_otp_email

logger = logging.getLogger(__name__)

GENERIC_RESET_SENT_MSG = (
    "If an active account with that email exists, a 6-digit OTP has been sent."
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hash_otp(email: str, otp: str) -> str:
    key = SECRET_KEY.encode("utf-8")
    msg = f"{email.strip().lower()}:{otp.strip()}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def generate_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def request_password_reset(db: Session, email: str) -> Tuple[bool, str, int]:
    """
    Generate and email a password reset OTP for an active user.
    Returns (ok, message, status_code).
    """
    clean_email = (email or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False, "Please enter a valid email address.", 400

    user = db.query(User).filter(User.email == clean_email).first()
    if not user or not user.is_active:
        return True, GENERIC_RESET_SENT_MSG, 200

    otp_cfg = get_otp_settings()
    now = _utcnow()

    latest = (
        db.query(PasswordResetOTP)
        .filter(
            PasswordResetOTP.user_id == user.id,
        )
        .order_by(PasswordResetOTP.id.desc())
        .first()
    )
    if latest and latest.created_at:
        created_utc = _as_utc(latest.created_at)
        elapsed = (now - created_utc).total_seconds()
        cooldown = otp_cfg["resend_cooldown_seconds"]
        if cooldown > 0 and elapsed < cooldown:
            return True, GENERIC_RESET_SENT_MSG, 200

    # Invalidate previous unused OTPs and prune old expired/used OTPs for this user
    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.is_used == 0,
    ).update({"is_used": 1})
    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.is_used == 1,
        PasswordResetOTP.created_at < now - timedelta(days=1),
    ).delete(synchronize_session=False)

    otp_code = generate_otp()
    expires_at = now + timedelta(minutes=otp_cfg["expire_minutes"])

    record = PasswordResetOTP(
        user_id=user.id,
        email=clean_email,
        otp_hash=_hash_otp(clean_email, otp_code),
        expires_at=expires_at,
        attempts=0,
        is_used=0,
        created_at=now,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    try:
        send_otp_email(
            to_email=clean_email,
            otp_code=otp_code,
            expire_minutes=otp_cfg["expire_minutes"],
        )
    except (EmailConfigurationError, EmailDeliveryError) as exc:
        db.delete(record)
        db.commit()
        logger.warning("Password reset email failed: %s", exc)

    return True, GENERIC_RESET_SENT_MSG, 200


def verify_password_reset_otp(
    db: Session,
    email: str,
    otp: str,
) -> Tuple[Optional[PasswordResetOTP], Optional[str], int]:
    """Validate an OTP without marking it used yet."""
    clean_email = (email or "").strip().lower()
    clean_otp = (otp or "").strip()

    if not clean_email or "@" not in clean_email:
        return None, "Please enter a valid email address.", 400
    if not clean_otp or len(clean_otp) != 6 or not clean_otp.isdigit():
        return None, "Please enter the 6-digit numeric OTP.", 400

    record = (
        db.query(PasswordResetOTP)
        .filter(
            PasswordResetOTP.email == clean_email,
            PasswordResetOTP.is_used == 0,
        )
        .order_by(PasswordResetOTP.id.desc())
        .first()
    )
    if not record:
        return None, "Invalid or expired OTP. Please request a new one.", 400

    otp_cfg = get_otp_settings()
    now = _utcnow()
    expires_utc = _as_utc(record.expires_at)

    if expires_utc and expires_utc <= now:
        record.is_used = 1
        db.commit()
        return None, "OTP has expired. Please request a new one.", 400

    if (record.attempts or 0) >= otp_cfg["max_attempts"]:
        record.is_used = 1
        db.commit()
        return None, "Too many invalid OTP attempts. Please request a new OTP.", 400

    expected_hash = _hash_otp(clean_email, clean_otp)
    if not hmac.compare_digest(record.otp_hash, expected_hash):
        next_attempt = PasswordResetOTP.attempts + 1
        db.query(PasswordResetOTP).filter(
            PasswordResetOTP.id == record.id,
            PasswordResetOTP.is_used == 0,
        ).update({
            PasswordResetOTP.attempts: next_attempt,
            PasswordResetOTP.is_used: case((next_attempt >= otp_cfg["max_attempts"], 1), else_=0),
        }, synchronize_session=False)
        db.commit()
        return None, "Invalid OTP. Please check the code and try again.", 400

    return record, None, 200


def reset_password_with_otp(
    db: Session,
    email: str,
    otp: str,
    new_password: str,
    confirm_password: Optional[str] = None,
) -> Tuple[bool, str, int]:
    """Verify OTP and reset the user's password."""
    if confirm_password is not None and new_password != confirm_password:
        return False, "Passwords do not match.", 400
    pwd_error = validate_password_strength(new_password)
    if pwd_error:
        return False, pwd_error, 400

    record, err, code = verify_password_reset_otp(db, email, otp)
    if err or not record:
        return False, err or "Invalid OTP.", code

    clean_email = (email or "").strip().lower()
    user = db.query(User).filter(User.id == record.user_id, User.email == clean_email).first()
    if not user or not user.is_active:
        return False, "Account is not available for password reset.", 400

    password_hash = hash_password(new_password)
    consumed = db.query(PasswordResetOTP).filter(
        PasswordResetOTP.id == record.id,
        PasswordResetOTP.is_used == 0,
        PasswordResetOTP.expires_at > _utcnow(),
        PasswordResetOTP.attempts < get_otp_settings()["max_attempts"],
    ).update({"is_used": 1}, synchronize_session=False)
    if not consumed:
        db.rollback()
        return False, "Invalid or expired OTP. Please request a new one.", 400

    user.password = password_hash
    db.query(PasswordResetOTP).filter(
        PasswordResetOTP.user_id == user.id,
        PasswordResetOTP.is_used == 0,
    ).update({"is_used": 1})
    db.commit()

    return True, "Password reset successfully. Please log in with your new password.", 200
