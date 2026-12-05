from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.auth import VALID_ROLES, hash_password, require_roles, validate_password_strength
from backend.database import get_db
from backend.model import User
from backend.schemas import UserCreate, UserOut, UserUpdate

router = APIRouter(
    prefix="/api/users",
    tags=["Users"],
)


def would_remove_last_active_admin(
    db: Session,
    target_user: User,
    new_role: str | None = None,
    new_is_active: int | None = None,
) -> bool:
    """Return True if updating/deleting target_user would leave zero active Admins."""
    if (target_user.role or "").lower() != "admin" or not target_user.is_active:
        return False

    resulting_role = (new_role if new_role is not None else target_user.role or "").lower()
    resulting_active = target_user.is_active if new_is_active is None else int(bool(new_is_active))
    if resulting_role == "admin" and resulting_active == 1:
        return False

    other_active_admin = (
        db.query(User.id)
        .filter(
            User.id != target_user.id,
            User.role == "Admin",
            User.is_active == 1,
        )
        .first()
    )
    return other_active_admin is None


@router.get("", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin")),
):
    return db.query(User).order_by(User.id.desc()).all()


@router.post("", response_model=UserOut)
def create_user(
    data: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("Admin")),
):
    clean_email = data.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    existing = db.query(User).filter(User.email == clean_email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    if data.role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {VALID_ROLES}")

    pwd_error = validate_password_strength(data.password)
    if pwd_error:
        raise HTTPException(status_code=400, detail=pwd_error)

    user = User(
        email=clean_email,
        password=hash_password(data.password),
        role=data.role,
        full_name=data.full_name.strip() if data.full_name else None,
        is_active=data.is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    data: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if would_remove_last_active_admin(db, user, new_is_active=0):
        raise HTTPException(status_code=400, detail="Cannot delete the last active Admin")

    values = data.model_dump(exclude_unset=True)
    if "role" in values and values["role"] not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {VALID_ROLES}")

    if "is_active" in values and user.id == current_user.id and values["is_active"] == 0:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own account")

    if would_remove_last_active_admin(
        db,
        user,
        new_role=values.get("role"),
        new_is_active=values.get("is_active"),
    ):
        raise HTTPException(status_code=400, detail="Cannot demote or deactivate the last active Admin")

    if "password" in values and values["password"]:
        pwd_error = validate_password_strength(values["password"])
        if pwd_error:
            raise HTTPException(status_code=400, detail=pwd_error)
        values["password"] = hash_password(values["password"])
    else:
        values.pop("password", None)

    if "email" in values and values["email"]:
        clean_email = values["email"].strip().lower()
        if "@" not in clean_email:
            raise HTTPException(status_code=400, detail="Please enter a valid email address.")
        dup = db.query(User).filter(User.email == clean_email, User.id != user_id).first()
        if dup:
            raise HTTPException(status_code=400, detail="Email already registered")
        values["email"] = clean_email

    if "full_name" in values:
        values["full_name"] = values["full_name"].strip() if values["full_name"] else None

    for key, value in values.items():
        setattr(user, key, value)

    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("Admin")),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if would_remove_last_active_admin(db, user, new_is_active=0):
        raise HTTPException(status_code=400, detail="Cannot delete the last active Admin")

    db.delete(user)
    db.commit()
    return {"message": "User deleted successfully."}
