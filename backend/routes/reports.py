from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.database import get_db
from backend.model import User
from backend.services.analytics_service import get_reports_analytics

router = APIRouter(
    prefix="/api/reports",
    tags=["Reports"],
)


@router.get("")
def reports(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return get_reports_analytics(db)
