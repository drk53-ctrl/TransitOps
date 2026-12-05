from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from backend.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    validate_password_strength,
    verify_password,
)
from backend.database import get_db
from backend.model import User
from backend.rate_limit import rate_limit
from backend.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    Token,
    UserCreate,
    UserOut,
    UserProfileUpdate,
    VerifyOTPRequest,
)
from backend.services.password_reset_service import (
    request_password_reset,
    reset_password_with_otp,
    verify_password_reset_otp,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "frontend" / "templates"))

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


def _is_https_request(request: Request) -> bool:
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded_proto == "https"


def _assign_public_signup_role(db: Session) -> str:
    """Bootstrap the very first account as Admin; all subsequent public signups are Staff."""
    return "Admin" if db.query(User.id).first() is None else "Staff"


@router.post("/signup")
def signup(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("Staff"),
    full_name: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("signup", max_requests=20, window_seconds=300)),
):
    clean_email = email.strip().lower()
    if not clean_email or "@" not in clean_email:
        return templates.TemplateResponse(
            request=request,
            name="signup.html",
            context={"error": "Please enter a valid email address."},
            status_code=400,
        )

    existing = db.query(User).filter(User.email == clean_email).first()
    if existing:
        return templates.TemplateResponse(
            request=request,
            name="signup.html",
            context={"error": "Email is already registered."},
            status_code=400,
        )

    pwd_error = validate_password_strength(password)
    if pwd_error:
        return templates.TemplateResponse(
            request=request,
            name="signup.html",
            context={"error": pwd_error},
            status_code=400,
        )

    chosen_role = _assign_public_signup_role(db)

    user = User(
        email=clean_email,
        password=hash_password(password),
        role=chosen_role,
        full_name=full_name.strip() if full_name else None,
        is_active=1,
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return RedirectResponse(url="/login?registered=1", status_code=303)


@router.post("/login")
def login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("login", max_requests=20, window_seconds=60)),
):
    clean_email = username.strip().lower()
    user = db.query(User).filter(User.email == clean_email).first()

    if not user or not verify_password(password, user.password):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Invalid email or password."},
            status_code=401,
        )

    if not user.is_active:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "This account is deactivated. Contact an administrator."},
            status_code=403,
        )

    token = create_access_token(
        {
            "email": user.email,
            "role": user.role,
            "user_id": user.id,
        }
    )

    response = RedirectResponse(url="/dashboard", status_code=303)
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
    )
    return response


@router.post("/token", response_model=Token)
def login_for_access_token(
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("token", max_requests=20, window_seconds=60)),
):
    clean_email = username.strip().lower()
    user = db.query(User).filter(User.email == clean_email).first()
    if not user or not verify_password(password, user.password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated")

    token = create_access_token(
        {"email": user.email, "role": user.role, "user_id": user.id}
    )
    return {"access_token": token, "token_type": "bearer"}


@router.post("/api-signup", response_model=UserOut)
def api_signup(
    data: UserCreate,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("api_signup", max_requests=20, window_seconds=300)),
):
    clean_email = data.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == clean_email).first():
        raise HTTPException(status_code=400, detail="Email is already registered.")
    pwd_error = validate_password_strength(data.password)
    if pwd_error:
        raise HTTPException(status_code=400, detail=pwd_error)

    chosen_role = _assign_public_signup_role(db)
    user = User(
        email=clean_email,
        password=hash_password(data.password),
        role=chosen_role,
        full_name=data.full_name.strip() if data.full_name else None,
        is_active=1,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/me", response_model=UserOut)
def read_current_user(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me", response_model=UserOut)
def update_current_user(
    data: UserProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.full_name = data.full_name.strip() if data.full_name and data.full_name.strip() else None
    db.commit()
    db.refresh(current_user)
    return current_user


@router.post("/change-password")
def change_password(
    data: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(data.current_password, current_user.password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if data.confirm_password is not None and data.new_password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")
    pwd_error = validate_password_strength(data.new_password)
    if pwd_error:
        raise HTTPException(status_code=400, detail=pwd_error)

    current_user.password = hash_password(data.new_password)
    db.commit()
    return {"message": "Password updated successfully."}


@router.get("/logout")
def logout():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("access_token")
    return response


@router.post("/forgot-password")
def forgot_password_submit(
    request: Request,
    email: str = Form(...),
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("forgot_password_web", max_requests=10, window_seconds=300)),
):
    ok, msg, code = request_password_reset(db, email)
    if not ok:
        return templates.TemplateResponse(
            request=request,
            name="forgot_password.html",
            context={"error": msg, "email": email.strip()},
            status_code=code,
        )
    encoded_email = quote(email.strip().lower())
    return RedirectResponse(
        url=f"/reset-password?email={encoded_email}&sent=1",
        status_code=303,
    )


@router.post("/reset-password")
def reset_password_submit(
    request: Request,
    email: str = Form(...),
    otp: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("reset_password_web", max_requests=15, window_seconds=300)),
):
    ok, msg, code = reset_password_with_otp(
        db=db,
        email=email,
        otp=otp,
        new_password=new_password,
        confirm_password=confirm_password,
    )
    if not ok:
        return templates.TemplateResponse(
            request=request,
            name="reset_password.html",
            context={"error": msg, "email": email.strip()},
            status_code=code,
        )
    return RedirectResponse(url="/login?reset=1", status_code=303)


@router.post("/api-forgot-password")
def api_forgot_password(
    data: ForgotPasswordRequest,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("forgot_password", max_requests=10, window_seconds=300)),
):
    ok, msg, code = request_password_reset(db, data.email)
    if not ok:
        raise HTTPException(status_code=code, detail=msg)
    return {"message": msg}


@router.post("/api-verify-otp")
def api_verify_otp(
    data: VerifyOTPRequest,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("verify_otp", max_requests=15, window_seconds=300)),
):
    _, err, code = verify_password_reset_otp(db, data.email, data.otp)
    if err:
        raise HTTPException(status_code=code, detail=err)
    return {"valid": True, "message": "OTP verified."}


@router.post("/api-reset-password")
def api_reset_password(
    data: ResetPasswordRequest,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit("reset_password", max_requests=15, window_seconds=300)),
):
    ok, msg, code = reset_password_with_otp(
        db=db,
        email=data.email,
        otp=data.otp,
        new_password=data.new_password,
        confirm_password=data.confirm_password,
    )
    if not ok:
        raise HTTPException(status_code=code, detail=msg)
    return {"message": msg}
