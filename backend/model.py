from datetime import date, datetime, timezone
from sqlalchemy import Column, Date, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from backend.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password = Column(String, nullable=False)
    role = Column(String, default="Staff")
    full_name = Column(String, nullable=True)
    is_active = Column(Integer, default=1)
    created_at = Column(DateTime, default=_utcnow)


class PasswordResetOTP(Base):
    __tablename__ = "password_reset_otps"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    email = Column(String, index=True, nullable=False)
    otp_hash = Column(String, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0)
    is_used = Column(Integer, default=0)
    created_at = Column(DateTime, default=_utcnow)


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_number = Column(String, unique=True, nullable=False)
    vehicle_type = Column(String, nullable=False)
    model = Column(String, nullable=True)
    year = Column(Integer, nullable=True)
    capacity = Column(Float, nullable=True)
    odometer = Column(Float, default=0.0)
    acquisition_cost = Column(Float, default=0.0)
    status = Column(String, default="Available")
    created_at = Column(DateTime, default=_utcnow)

    trips = relationship("Trip", back_populates="vehicle", cascade="all, delete-orphan")
    maintenance = relationship("Maintenance", back_populates="vehicle", cascade="all, delete-orphan")
    fuel_records = relationship("Fuel", back_populates="vehicle", cascade="all, delete-orphan")
    expenses = relationship("Expense", back_populates="vehicle")


class Driver(Base):
    __tablename__ = "drivers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    phone = Column(String, nullable=True)
    license_number = Column(String, unique=True, nullable=False)
    license_category = Column(String, default="Commercial")
    license_expiry = Column(Date, nullable=True)
    safety_score = Column(Float, default=100.0)
    incident_count = Column(Integer, default=0)
    safety_notes = Column(String, nullable=True)
    status = Column(String, default="Available")
    created_at = Column(DateTime, default=_utcnow)

    trips = relationship("Trip", back_populates="driver", cascade="all, delete-orphan")


class Trip(Base):
    __tablename__ = "trips"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    driver_id = Column(Integer, ForeignKey("drivers.id"), nullable=False)
    source = Column(String, nullable=False)
    destination = Column(String, nullable=False)
    cargo_weight = Column(Float, default=0.0)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    scheduled_start = Column(DateTime, nullable=True)
    scheduled_end = Column(DateTime, nullable=True)
    distance = Column(Float, default=0.0)
    actual_distance = Column(Float, nullable=True)
    start_odometer = Column(Float, nullable=True)
    end_odometer = Column(Float, nullable=True)
    fuel_used = Column(Float, nullable=True)
    toll_cost = Column(Float, default=0.0)
    revenue = Column(Float, default=0.0)
    notes = Column(String, nullable=True)
    status = Column(String, default="Running")
    created_at = Column(DateTime, default=_utcnow)

    vehicle = relationship("Vehicle", back_populates="trips")
    driver = relationship("Driver", back_populates="trips")
    fuel_records = relationship("Fuel", back_populates="trip")
    expenses = relationship("Expense", back_populates="trip")


class Maintenance(Base):
    __tablename__ = "maintenance"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    service_type = Column(String, default="Routine Service")
    description = Column(String, nullable=True)
    service_date = Column(Date, nullable=True)
    next_service_date = Column(Date, nullable=True)
    cost = Column(Float, default=0.0)
    status = Column(String, default="Pending")
    created_at = Column(DateTime, default=_utcnow)

    vehicle = relationship("Vehicle", back_populates="maintenance")


class Fuel(Base):
    __tablename__ = "fuel"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    trip_id = Column(Integer, ForeignKey("trips.id"), nullable=True)
    quantity = Column(Float, nullable=False)
    cost = Column(Float, nullable=False)
    odometer = Column(Float, nullable=True)
    station = Column(String, nullable=True)
    date = Column(Date, default=date.today)
    created_at = Column(DateTime, default=_utcnow)

    vehicle = relationship("Vehicle", back_populates="fuel_records")
    trip = relationship("Trip", back_populates="fuel_records")


class Expense(Base):
    __tablename__ = "expenses"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=True)
    trip_id = Column(Integer, ForeignKey("trips.id"), nullable=True)
    category = Column(String, nullable=False)
    description = Column(String, nullable=True)
    amount = Column(Float, nullable=False)
    date = Column(Date, default=date.today)
    source_type = Column(String, default="manual")
    source_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_utcnow)

    vehicle = relationship("Vehicle", back_populates="expenses")
    trip = relationship("Trip", back_populates="expenses")
