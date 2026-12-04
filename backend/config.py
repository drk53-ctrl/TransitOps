import os
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_env_file(env_path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not env_path.is_file():
        return values

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        values[key] = val
    return values


def load_env_file(env_path: Path = BASE_DIR / ".env") -> None:
    """Load non-empty key=value pairs from .env into os.environ without overwriting existing env vars."""
    if os.environ.get("RENDER") == "true":
        return
    for key, val in _parse_env_file(env_path).items():
        if val != "":
            os.environ.setdefault(key, val)


def _as_bool(value: str, default: bool = False) -> bool:
    if not value:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _as_int(value: str, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def get_smtp_settings() -> dict:
    load_env_file()
    port = _as_int(os.environ.get("SMTP_PORT", "587"), 587)
    username = os.environ.get("SMTP_USERNAME", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    from_email = os.environ.get("SMTP_FROM_EMAIL", "").strip() or username
    from_name = os.environ.get("SMTP_FROM_NAME", "TransitOps").strip() or "TransitOps"
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    if host.lower() == "smtp.gmail.com" and " " in password and len(password.replace(" ", "")) == 16:
        password = password.replace(" ", "")
    use_ssl = _as_bool(os.environ.get("SMTP_USE_SSL", ""), default=(port == 465))
    use_tls = _as_bool(os.environ.get("SMTP_USE_TLS", ""), default=(not use_ssl))

    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_email": from_email,
        "from_name": from_name,
        "use_ssl": use_ssl,
        "use_tls": use_tls,
    }


def get_otp_settings() -> dict:
    load_env_file()
    return {
        "expire_minutes": max(1, _as_int(os.environ.get("OTP_EXPIRE_MINUTES", "10"), 10)),
        "max_attempts": max(1, _as_int(os.environ.get("OTP_MAX_ATTEMPTS", "5"), 5)),
        "resend_cooldown_seconds": max(
            0, _as_int(os.environ.get("OTP_RESEND_COOLDOWN_SECONDS", "60"), 60)
        ),
    }


load_env_file()
