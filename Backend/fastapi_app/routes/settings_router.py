# fastapi_app/routes/settings_router.py
"""
Routes for settings management matching Figma design.
"""
from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status, Body, File, UploadFile
from sqlalchemy.orm import Session

from fastapi_app.db.session import get_db
from fastapi_app.services.settings.settings_service import SettingsService
from fastapi_app.schemas.settings_schema import (
    ProfileSettingsUpdate,
    GeneralPreferencesUpdate,
    NotificationSettingsUpdate,
    ChangePasswordRequest,
    Enable2FARequest,
    TwoFADisableConfirmRequest,
    Verify2FARequest,
    TwoFASetupResponse,
    RecoveryCodesResponse,
    SessionResponse,
    CompleteSettingsResponse,
    AvatarUploadResponse,
)
# Use get_current_user from your dependencies
from fastapi_app.core.dependencies import get_current_user
from fastapi_app.models.auth_model import User

router = APIRouter(prefix="/api/settings", tags=["Settings"])


# ==================== Helper Dependencies ====================

def get_settings_service(db: Session = Depends(get_db)) -> SettingsService:
    """Get settings service instance."""
    return SettingsService(db)


def get_current_user_id(current_user: User = Depends(get_current_user)) -> int:
    """Get current user ID from authenticated user."""
    return current_user.id


# ==================== Complete Settings ====================

@router.get("/all", response_model=CompleteSettingsResponse)
async def get_all_settings(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get all user settings."""
    return service.get_all_settings(user_id)


# ==================== Profile Settings (AM Section) ====================

@router.get("/profile", response_model=Dict[str, Any])
async def get_profile(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get user profile information."""
    return service.get_profile(user_id)


@router.put("/profile", response_model=Dict[str, Any])
async def update_profile(
    data: ProfileSettingsUpdate,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Update user profile information (display name)."""
    return service.update_profile(user_id, data)


@router.post("/avatar", response_model=AvatarUploadResponse)
async def upload_avatar(
    file: UploadFile = File(...),
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> AvatarUploadResponse:
    """Upload user avatar/photo."""
    # TODO: Implement file upload to S3 or local storage
    # For now, returning a placeholder
    avatar_url = f"/media/avatars/{user_id}.jpg"
    return service.update_avatar(user_id, avatar_url)


# ==================== General Preferences ====================

@router.get("/preferences", response_model=Dict[str, Any])
async def get_preferences(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get user preferences."""
    return service.get_preferences(user_id)


@router.put("/preferences", response_model=Dict[str, Any])
async def update_preferences(
    data: GeneralPreferencesUpdate,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Update user preferences."""
    return service.update_preferences(user_id, data)


# ==================== Notification Settings ====================

@router.get("/notifications", response_model=Dict[str, Any])
async def get_notification_settings(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get notification settings."""
    return service.get_notification_settings(user_id)


@router.put("/notifications", response_model=Dict[str, Any])
async def update_notification_settings(
    data: NotificationSettingsUpdate,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Update notification settings."""
    return service.update_notification_settings(user_id, data)


# ==================== Security Settings ====================

@router.put("/change-password", response_model=Dict[str, str])
async def change_password(
    data: ChangePasswordRequest,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, str]:
    """Change user password."""
    service.change_password(user_id, data)
    return {"message": "Password changed successfully"}


# ==================== Two-Factor Authentication ====================

@router.post("/two-factor/setup", response_model=TwoFASetupResponse)
async def setup_two_factor(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> TwoFASetupResponse:
    """Set up two-factor authentication with QR code."""
    return service.setup_two_factor(user_id)


@router.post("/two-factor/enable", response_model=Dict[str, str])
async def enable_two_factor(
    data: Enable2FARequest,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, str]:
    """Enable two-factor authentication."""
    service.enable_two_factor(user_id, data)
    return {"message": "Two-factor authentication enabled successfully"}


@router.post("/two-factor/disable", response_model=Dict[str, str])
async def disable_two_factor(
    data: TwoFADisableConfirmRequest,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, str]:
    """Disable two-factor authentication with password confirmation."""
    service.disable_two_factor(user_id, data)
    return {"message": "Two-factor authentication disabled successfully"}


@router.post("/two-factor/verify", response_model=Dict[str, bool])
async def verify_two_factor(
    data: Verify2FARequest,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, bool]:
    """Verify a 2FA code."""
    valid = service.verify_two_factor(user_id, data)
    return {"valid": valid}


@router.get("/two-factor/status", response_model=Dict[str, Any])
async def get_two_factor_status(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get two-factor authentication status."""
    return service.get_two_factor_status(user_id)


@router.get("/two-factor/recovery-codes", response_model=RecoveryCodesResponse)
async def get_recovery_codes(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> RecoveryCodesResponse:
    """Get recovery codes for two-factor authentication."""
    return service.get_recovery_codes(user_id)


@router.post("/two-factor/regenerate-codes", response_model=RecoveryCodesResponse)
async def regenerate_recovery_codes(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> RecoveryCodesResponse:
    """Regenerate recovery codes for two-factor authentication."""
    return service.regenerate_recovery_codes(user_id)


# ==================== Session Timeout Alerts ====================

@router.get("/session-timeout-alerts", response_model=Dict[str, bool])
async def get_session_timeout_alerts(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, bool]:
    """Get session timeout alerts preference."""
    enabled = service.get_session_timeout_alerts(user_id)
    return {"enabled": enabled}


@router.put("/session-timeout-alerts", response_model=Dict[str, bool])
async def update_session_timeout_alerts(
    enabled: bool = Body(..., embed=True),
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, bool]:
    """Update session timeout alerts preference."""
    result = service.update_session_timeout_alerts(user_id, enabled)
    return {"enabled": result}


# ==================== Session Management ====================

@router.get("/sessions", response_model=SessionResponse)
async def get_sessions(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, Any]:
    """Get all active sessions for the current user."""
    sessions = service.get_sessions(user_id)
    total = service.get_session_count(user_id)
    return {
        "sessions": [s.model_dump() for s in sessions],
        "total_active_sessions": total
    }


@router.post("/sessions/sign-out-others", response_model=Dict[str, Any])
async def sign_out_other_sessions(
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
    current_session_id: str = Body(..., embed=True),
) -> Dict[str, Any]:
    """Sign out all other sessions."""
    count = service.sign_out_other_sessions(user_id, current_session_id)
    return {
        "message": f"Signed out {count} other sessions",
        "sessions_signed_out": count
    }


@router.post("/sessions/{session_id}/sign-out", response_model=Dict[str, str])
async def sign_out_session(
    session_id: str,
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, str]:
    """Sign out a specific session."""
    service.sign_out_session(user_id, session_id)
    return {"message": "Session signed out successfully"}


@router.post("/sessions/update-active", response_model=Dict[str, str])
async def update_session_active(
    session_id: str = Body(..., embed=True),
    user_id: int = Depends(get_current_user_id),
    service: SettingsService = Depends(get_settings_service),
) -> Dict[str, str]:
    """Update last active timestamp for a session."""
    service.update_last_active(user_id, session_id)
    return {"message": "Session activity updated"}