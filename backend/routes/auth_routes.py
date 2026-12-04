from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from backend.auth import (
    VALID_ROLES,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from backend.database import get_db
from backend.model import User
from backend.schemas import (
    ForgotPasswordRequest,
    ResetPasswordRequest,
    Token,
    UserCreate,
    UserOut,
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


@router.post("/signup")
def signup(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("Staff"),
    full_name: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    clean_email = email.strip().lower()
    existing = db.query(User).filter(User.email == clean_email).first()

    if existing:
        return templates.TemplateResponse(
            request=request,
            name="signup.html",
            context={"error": "Email is already registered."},
            status_code=400,
        )

    if len(password) < 4:
        return templates.TemplateResponse(
            request=request,
            name="signup.html",
            context={"error": "Password must be at least 4 characters."},
            status_code=400,
        )

    chosen_role = role if role in VALID_ROLES else "Staff"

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
    )
    return response


@router.post("/token", response_model=Token)
def login_for_access_token(
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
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
def api_signup(data: UserCreate, db: Session = Depends(get_db)):
    clean_email = data.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == clean_email).first():
        raise HTTPException(status_code=400, detail="Email is already registered.")
    if len(data.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters.")
    if len(data.password.encode("utf-8")) > 72:
        raise HTTPException(status_code=400, detail="Password must be 72 bytes or fewer.")

    normalized_role = (data.role or "Staff").strip().title()
    chosen_role = normalized_role if normalized_role in VALID_ROLES else "Staff"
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
):
    ok, msg, code = request_password_reset(db, data.email)
    if not ok:
        raise HTTPException(status_code=code, detail=msg)
    return {"message": msg}


@router.post("/api-verify-otp")
def api_verify_otp(
    data: VerifyOTPRequest,
    db: Session = Depends(get_db),
):
    _, err, code = verify_password_reset_otp(db, data.email, data.otp)
    if err:
        raise HTTPException(status_code=code, detail=err)
    return {"valid": True, "message": "OTP verified."}


@router.post("/api-reset-password")
def api_reset_password(
    data: ResetPasswordRequest,
    db: Session = Depends(get_db),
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
