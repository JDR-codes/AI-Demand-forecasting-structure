# fastapi_app/schemas/settings_schema.py
"""
Pydantic schemas for settings module matching Figma design.
"""
from pydantic import BaseModel, Field, EmailStr, field_validator
from typing import Optional, Dict, List, Any
from datetime import datetime
from enum import Enum


# ==================== Enums matching Figma options ====================

class LanguageEnum(str, Enum):
    ENGLISH = "English"
    SPANISH = "Spanish"
    FRENCH = "French"
    GERMAN = "German"
    CHINESE = "Chinese"
    JAPANESE = "Japanese"


class DateFormatEnum(str, Enum):
    MM_DD_YYYY = "mm/dd/yyyy"
    DD_MM_YYYY = "dd/mm/yyyy"
    YYYY_MM_DD = "yyyy/mm/dd"


class LandingPageEnum(str, Enum):
    DASHBOARD = "Dashboard"
    DATA_INTEGRATION = "Data Integration"
    DATA_PROCESSING = "Data Processing"
    FORECASTING_ENGINE = "Forecasting Engine"
    RECOMMENDATION_ENGINE = "Recommendation Engine"
    SIMULATION_ENGINE = "Simulation Engine"
    INVENTORY_OPTIMIZATION = "Inventory Optimization"
    ALERTS = "Alerts"
    REPORTS = "Reports"


class TimezoneEnum(str, Enum):
    UTC_05_00 = "UTC -05:00 Eastern Time (ET)"
    UTC_04_00 = "UTC -04:00 Eastern Time (ET)"  # Daylight
    UTC_00_00 = "UTC +00:00 Greenwich Mean Time (GMT)"
    UTC_01_00 = "UTC +01:00 Central European Time (CET)"
    UTC_08_00 = "UTC +08:00 Singapore Time (SGT)"
    UTC_09_00 = "UTC +09:00 Japan Standard Time (JST)"
    UTC_10_00 = "UTC +10:00 Australian Eastern Time (AET)"


class NotificationChannelEnum(str, Enum):
    EMAIL = "email"
    IN_APP = "in_app"
    PUSH = "push"


class NotificationModuleEnum(str, Enum):
    DATA_INTEGRATION = "data_integration"
    FORECASTING_ENGINE = "forecasting_engine"
    RECOMMENDATION_ENGINE = "recommendation_engine"
    SIMULATION_ENGINE = "simulation_engine"
    INVENTORY_OPTIMIZATION = "inventory_optimization"
    ALERTS = "alerts"
    REPORTS = "reports"


# ==================== Profile Settings (AM Section) ====================

class ProfileSettingsBase(BaseModel):
    display_name: Optional[str] = Field(None, max_length=255)


class ProfileSettingsUpdate(ProfileSettingsBase):
    pass


class ProfileSettingsResponse(BaseModel):
    display_name: str
    email: EmailStr
    role: str
    employee_id: Optional[str] = None
    avatar_url: Optional[str] = None
    
    class Config:
        from_attributes = True


# ==================== General Preferences ====================

class GeneralPreferencesBase(BaseModel):
    language: LanguageEnum = LanguageEnum.ENGLISH
    timezone: str = "UTC -05:00 Eastern Time (ET)"
    date_format: DateFormatEnum = DateFormatEnum.MM_DD_YYYY
    default_landing_page: LandingPageEnum = LandingPageEnum.DASHBOARD
    use_24hour_time: bool = False  # Matches "24-hour time format" toggle
    dark_mode: bool = False  # Matches "Dark mode" toggle


class GeneralPreferencesUpdate(GeneralPreferencesBase):
    pass


class GeneralPreferencesResponse(GeneralPreferencesBase):
    user_id: int
    
    class Config:
        from_attributes = True


# ==================== Notification Settings ====================

class NotificationChannels(BaseModel):
    """Matches "Notification channels" section."""
    email: bool = True
    in_app: bool = True
    push: bool = False


class NotificationModules(BaseModel):
    """Matches "Notify me about" section."""
    data_integration: bool = True
    forecasting_engine: bool = True
    recommendation_engine: bool = True
    simulation_engine: bool = True
    inventory_optimization: bool = True
    alerts: bool = True
    reports: bool = True


class NotificationSettingsBase(BaseModel):
    channels: NotificationChannels = Field(default_factory=NotificationChannels)
    modules: NotificationModules = Field(default_factory=NotificationModules)


class NotificationSettingsUpdate(NotificationSettingsBase):
    pass


class NotificationSettingsResponse(NotificationSettingsBase):
    user_id: int
    
    class Config:
        from_attributes = True


# ==================== Security Settings ====================

class ChangePasswordRequest(BaseModel):
    """Matches "Change Password" form."""
    current_password: str
    new_password: str = Field(..., min_length=8)
    confirm_password: str = Field(..., min_length=8)
    
    @field_validator('confirm_password')
    def passwords_match(cls, v, info):
        if 'new_password' in info.data and v != info.data['new_password']:
            raise ValueError('Passwords do not match')
        return v


class Enable2FARequest(BaseModel):
    """Matches 2FA verification code input."""
    verification_code: str = Field(..., min_length=6, max_length=6)
    
    @field_validator('verification_code')
    def validate_code(cls, v):
        if not v.isdigit():
            raise ValueError('Verification code must contain only digits')
        return v


class Disable2FARequest(BaseModel):
    """Matches "Disable two-factor authentication?" confirmation."""
    password: str


class Verify2FARequest(BaseModel):
    verification_code: str = Field(..., min_length=6, max_length=6)
    
    @field_validator('verification_code')
    def validate_code(cls, v):
        if not v.isdigit():
            raise ValueError('Verification code must contain only digits')
        return v


class TwoFASetupResponse(BaseModel):
    """Matches 2FA setup modal with QR code."""
    secret: str
    qr_code_url: str
    recovery_codes: List[str]  # Matches "Save your recovery codes" section


class TwoFAStatusResponse(BaseModel):
    """Matches 2FA status display."""
    enabled: bool
    enabled_at: Optional[datetime] = None


class RecoveryCodesResponse(BaseModel):
    """Matches recovery codes display."""
    codes: List[str]


class TwoFADisableConfirmRequest(BaseModel):
    password: str


# ==================== Session Management ====================

class SessionDevice(BaseModel):
    """Matches session row in the table."""
    device: str  # "Chrome on Windows"
    browser: str  # "Chrome"
    os: str  # "Windows"
    ip_address: str  # "103.24.18.16"
    location: str  # "Dallas, United States"
    last_active_at: datetime  # "Active now", "2 hours ago", "Yesterday, 08:45 PM"
    is_current: bool  # Shows "Current" badge
    is_active: bool
    created_at: datetime
    expires_at: datetime


class SessionResponse(BaseModel):
    """Matches sessions list with counts."""
    sessions: List[SessionDevice]
    total_active_sessions: int


class SignOutOtherSessionsRequest(BaseModel):
    current_session_id: str


class SignOutSessionRequest(BaseModel):
    session_id: str


# ==================== Complete Settings ====================

class CompleteSettingsResponse(BaseModel):
    """Complete settings response matching the Figma design."""
    profile: ProfileSettingsResponse
    preferences: GeneralPreferencesResponse
    notifications: NotificationSettingsResponse
    security: TwoFAStatusResponse
    sessions: List[SessionDevice]
    
    class Config:
        from_attributes = True


# ==================== Avatar/Photo Upload ====================

class AvatarUploadResponse(BaseModel):
    avatar_url: str
    message: str


# ==================== 2FA Recovery Codes Save ====================

class RecoveryCodesSavedResponse(BaseModel):
    message: str
    recovery_codes: List[str]