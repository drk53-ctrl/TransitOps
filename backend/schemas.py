import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


VehicleStatus = Literal["Available", "On Trip", "Maintenance", "Inactive"]
DriverStatus = Literal["Available", "On Trip", "Inactive"]
TripStatus = Literal["Running", "Dispatched", "Scheduled", "Draft", "Completed", "Cancelled"]
MaintenanceStatus = Literal["Pending", "In Progress", "Completed"]


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    email: Optional[str] = None
    role: Optional[str] = None


class ForgotPasswordRequest(BaseModel):
    email: str


class VerifyOTPRequest(BaseModel):
    email: str
    otp: str


class ResetPasswordRequest(BaseModel):
    email: str
    otp: str
    new_password: str
    confirm_password: Optional[str] = None


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    confirm_password: Optional[str] = None


class UserBase(BaseModel):
    email: str
    role: str = "Staff"
    full_name: Optional[str] = None
    is_active: int = 1


class UserCreate(UserBase):
    password: str


class UserUpdate(BaseModel):
    email: Optional[str] = None
    role: Optional[str] = None
    full_name: Optional[str] = None
    is_active: Optional[int] = None
    password: Optional[str] = None


class UserOut(UserBase):
    id: int
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class VehicleBase(BaseModel):
    vehicle_number: str
    vehicle_type: str
    model: Optional[str] = None
    year: Optional[int] = None
    capacity: Optional[float] = Field(default=None, ge=0)
    odometer: Optional[float] = Field(default=0.0, ge=0)
    acquisition_cost: Optional[float] = Field(default=0.0, ge=0)
    status: Optional[VehicleStatus] = "Available"


class VehicleCreate(VehicleBase):
    pass


class VehicleUpdate(BaseModel):
    vehicle_number: Optional[str] = None
    vehicle_type: Optional[str] = None
    model: Optional[str] = None
    year: Optional[int] = None
    capacity: Optional[float] = Field(default=None, ge=0)
    odometer: Optional[float] = Field(default=None, ge=0)
    acquisition_cost: Optional[float] = Field(default=None, ge=0)
    status: Optional[VehicleStatus] = None


class VehicleOut(VehicleBase):
    id: int
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class DriverBase(BaseModel):
    name: str
    phone: Optional[str] = None
    license_number: str
    license_category: Optional[str] = "Commercial"
    license_expiry: Optional[dt.date] = None
    safety_score: Optional[float] = Field(default=100.0, ge=0, le=100)
    incident_count: Optional[int] = Field(default=0, ge=0)
    safety_notes: Optional[str] = None
    status: Optional[DriverStatus] = "Available"


class DriverCreate(DriverBase):
    pass


class DriverUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    license_number: Optional[str] = None
    license_category: Optional[str] = None
    license_expiry: Optional[dt.date] = None
    safety_score: Optional[float] = Field(default=None, ge=0, le=100)
    incident_count: Optional[int] = Field(default=None, ge=0)
    safety_notes: Optional[str] = None
    status: Optional[DriverStatus] = None


class DriverOut(DriverBase):
    id: int
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TripBase(BaseModel):
    vehicle_id: int
    driver_id: int
    source: str
    destination: str
    cargo_weight: float = Field(default=0.0, ge=0)
    distance: Optional[float] = Field(default=0.0, ge=0)
    scheduled_start: Optional[dt.datetime] = None
    scheduled_end: Optional[dt.datetime] = None
    toll_cost: Optional[float] = Field(default=0.0, ge=0)
    revenue: Optional[float] = Field(default=0.0, ge=0)
    notes: Optional[str] = None
    status: Optional[TripStatus] = "Running"


class TripCreate(TripBase):
    pass


class TripUpdate(BaseModel):
    source: Optional[str] = None
    destination: Optional[str] = None
    cargo_weight: Optional[float] = Field(default=None, ge=0)
    distance: Optional[float] = Field(default=None, ge=0)
    scheduled_start: Optional[dt.datetime] = None
    scheduled_end: Optional[dt.datetime] = None
    toll_cost: Optional[float] = Field(default=None, ge=0)
    revenue: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None
    status: Optional[TripStatus] = None
    end_time: Optional[dt.datetime] = None


class TripCompleteRequest(BaseModel):
    end_odometer: Optional[float] = Field(default=None, ge=0)
    fuel_used: Optional[float] = Field(default=None, ge=0)
    fuel_cost: Optional[float] = Field(default=None, ge=0)
    toll_cost: Optional[float] = Field(default=None, ge=0)
    revenue: Optional[float] = Field(default=None, ge=0)


class TripOut(TripBase):
    id: int
    start_time: Optional[dt.datetime] = None
    end_time: Optional[dt.datetime] = None
    actual_distance: Optional[float] = None
    start_odometer: Optional[float] = None
    end_odometer: Optional[float] = None
    fuel_used: Optional[float] = None
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class MaintenanceBase(BaseModel):
    vehicle_id: int
    service_type: Optional[str] = "Routine Service"
    description: Optional[str] = None
    service_date: Optional[dt.date] = None
    next_service_date: Optional[dt.date] = None
    cost: Optional[float] = Field(default=0.0, ge=0)
    status: Optional[MaintenanceStatus] = "Pending"


class MaintenanceCreate(MaintenanceBase):
    pass


class MaintenanceUpdate(BaseModel):
    service_type: Optional[str] = None
    description: Optional[str] = None
    service_date: Optional[dt.date] = None
    next_service_date: Optional[dt.date] = None
    cost: Optional[float] = Field(default=None, ge=0)
    status: Optional[MaintenanceStatus] = None


class MaintenanceOut(MaintenanceBase):
    id: int
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class FuelBase(BaseModel):
    vehicle_id: int
    trip_id: Optional[int] = None
    quantity: float = Field(gt=0)
    cost: float = Field(ge=0)
    odometer: Optional[float] = Field(default=None, ge=0)
    station: Optional[str] = None
    date: Optional[dt.date] = None


class FuelCreate(FuelBase):
    pass


class FuelUpdate(BaseModel):
    trip_id: Optional[int] = None
    quantity: Optional[float] = Field(default=None, gt=0)
    cost: Optional[float] = Field(default=None, ge=0)
    odometer: Optional[float] = Field(default=None, ge=0)
    station: Optional[str] = None
    date: Optional[dt.date] = None


class FuelOut(FuelBase):
    id: int
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)


class ExpenseBase(BaseModel):
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    category: str
    description: Optional[str] = None
    amount: float = Field(ge=0)
    date: Optional[dt.date] = None


class ExpenseCreate(ExpenseBase):
    pass


class ExpenseUpdate(BaseModel):
    vehicle_id: Optional[int] = None
    trip_id: Optional[int] = None
    category: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[float] = Field(default=None, ge=0)
    date: Optional[dt.date] = None


class ExpenseOut(ExpenseBase):
    id: int
    source_type: Optional[str] = "manual"
    source_id: Optional[int] = None
    created_at: Optional[dt.datetime] = None

    model_config = ConfigDict(from_attributes=True)
