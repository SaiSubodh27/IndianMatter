from pydantic import BaseModel, EmailStr
from typing import List, Optional
from datetime import datetime


class UserCreate(BaseModel):
    email: EmailStr
    password: str
    name: Optional[str] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class GoogleLogin(BaseModel):
    token: str


class PredictionHistory(BaseModel):
    material: str
    Ea: float
    conductivity: float
    timestamp: datetime


class SavedMaterial(BaseModel):
    material: str
    notes: Optional[str] = None
    saved_at: datetime


class UserInDB(BaseModel):
    email: EmailStr
    hashed_password: Optional[str] = None
    name: Optional[str] = None
    phone: Optional[str] = None
    organization: Optional[str] = None
    picture: Optional[str] = None
    role: str = "researcher"
    is_active: bool = True
    email_verified: bool = False
    provider: str = "email"
    providers: List[str] = ["email"]
    google_id: Optional[str] = None
    github_id: Optional[str] = None
    created_at: datetime
    last_login: datetime
    saved_materials: List[SavedMaterial] = []
    prediction_history: List[PredictionHistory] = []


class UserProfileUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    organization: Optional[str] = None


class Token(BaseModel):
    access_token: str
    token_type: str
    user: dict
    otp_sent: Optional[bool] = None


class LoginOTPResponse(BaseModel):
    status: str
    message: str
    email: str


class VerifyOTPRequest(BaseModel):
    email: EmailStr
    otp: str


class ResendOTPRequest(BaseModel):
    email: EmailStr


class MaterialSaveRequest(BaseModel):
    material: str
    notes: Optional[str] = None