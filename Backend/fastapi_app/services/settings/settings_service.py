# fastapi_app/services/settings/settings_service.py
"""
Service layer for settings management matching Figma design.
"""
import logging
import pyotp
import qrcode
import io
import base64
import secrets
from typing import Optional, Dict, List, Any
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_

from fastapi_app.models.auth_model import User
from fastapi_app.models.settings_model import UserSettings, UserSession
from fastapi_app.models.refresh_token_model import RefreshToken
from fastapi_app.schemas.settings_schema import (
    ProfileSettingsUpdate,
    GeneralPreferencesUpdate,
    NotificationSettingsUpdate,
    ChangePasswordRequest,
    Enable2FARequest,
    Verify2FARequest,
    TwoFASetupResponse,
    RecoveryCodesResponse,
    SessionDevice,
    TwoFADisableConfirmRequest,
    AvatarUploadResponse,
)
# FIX: Use hash_password instead of get_password_hash
from fastapi_app.core.security import hash_password, verify_password
from fastapi_app.core.exceptions import (
    NotFoundException,
    BadRequestException,
    UnauthorizedException,
    ConflictException,
)
from fastapi_app.services.auth.auth_service import revoke_all_user_refresh_tokens

logger = logging.getLogger(__name__)


class SettingsService:
    """Service for managing user settings matching Figma design."""
    
    def __init__(self, db: Session):
        self.db = db
    
    # ==================== Helper Methods ====================
    
    def _get_user(self, user_id: int) -> User:
        """Get user by ID."""
        user = self.db.query(User).filter(User.id == user_id).first()
        if not user:
            raise NotFoundException(f"User with ID {user_id} not found")
        return user
    
    def _get_or_create_settings(self, user_id: int) -> UserSettings:
        """Get or create user settings."""
        settings = self.db.query(UserSettings).filter(
            UserSettings.user_id == user_id
        ).first()
        
        if not settings:
            settings = UserSettings(user_id=user_id)
            self.db.add(settings)
            self.db.commit()
            self.db.refresh(settings)
        
        return settings
    
    def _get_active_sessions(self, user_id: int) -> List[UserSession]:
        """Get active sessions for a user."""
        return self.db.query(UserSession).filter(
            and_(
                UserSession.user_id == user_id,
                UserSession.is_active == True,
                UserSession.expires_at > datetime.utcnow()
            )
        ).order_by(UserSession.last_active_at.desc()).all()
    
    def _get_session_by_id(self, user_id: int, session_id: str) -> Optional[UserSession]:
        """Get a session by ID."""
        return self.db.query(UserSession).filter(
            and_(
                UserSession.user_id == user_id,
                UserSession.session_id == session_id,
                UserSession.is_active == True
            )
        ).first()
    
    # ==================== Profile Settings (AM Section) ====================
    
    def get_profile(self, user_id: int) -> Dict[str, Any]:
        """Get user profile information matching Figma."""
        user = self._get_user(user_id)
        settings = self._get_or_create_settings(user_id)
        
        return {
            "display_name": settings.display_name or user.name,
            "email": user.email,
            "role": user.role.display_name if user.role else "User",
            "employee_id": getattr(user, 'employee_id', None),
            "avatar_url": settings.avatar_url,
        }
    
    def update_profile(self, user_id: int, data: ProfileSettingsUpdate) -> Dict[str, Any]:
        """Update user profile information."""
        settings = self._get_or_create_settings(user_id)
        
        if data.display_name is not None:
            settings.display_name = data.display_name
        
        self.db.commit()
        self.db.refresh(settings)
        
        return self.get_profile(user_id)
    
    def update_avatar(self, user_id: int, avatar_url: str) -> AvatarUploadResponse:
        """Update user avatar/photo."""
        settings = self._get_or_create_settings(user_id)
        settings.avatar_url = avatar_url
        self.db.commit()
        
        return AvatarUploadResponse(
            avatar_url=avatar_url,
            message="Avatar updated successfully"
        )
    
    # ==================== General Preferences ====================
    
    def get_preferences(self, user_id: int) -> Dict[str, Any]:
        """Get user preferences matching Figma."""
        settings = self._get_or_create_settings(user_id)
        
        return {
            "user_id": user_id,
            "language": settings.language,
            "timezone": settings.timezone,
            "date_format": settings.date_format,
            "default_landing_page": settings.default_landing_page,
            "use_24hour_time": settings.use_24hour_time,
            "dark_mode": settings.dark_mode,
        }
    
    def update_preferences(self, user_id: int, data: GeneralPreferencesUpdate) -> Dict[str, Any]:
        """Update user preferences."""
        settings = self._get_or_create_settings(user_id)
        
        settings.language = data.language
        settings.timezone = data.timezone
        settings.date_format = data.date_format
        settings.default_landing_page = data.default_landing_page
        settings.use_24hour_time = data.use_24hour_time
        settings.dark_mode = data.dark_mode
        
        self.db.commit()
        self.db.refresh(settings)
        
        return self.get_preferences(user_id)
    
    # ==================== Notification Settings ====================
    
    def get_notification_settings(self, user_id: int) -> Dict[str, Any]:
        """Get notification settings matching Figma."""
        settings = self._get_or_create_settings(user_id)
        
        return {
            "user_id": user_id,
            "channels": settings.notification_channels or {
                "email": True,
                "in_app": True,
                "push": False
            },
            "modules": settings.notification_modules or {
                "data_integration": True,
                "forecasting_engine": True,
                "recommendation_engine": True,
                "simulation_engine": True,
                "inventory_optimization": True,
                "alerts": True,
                "reports": True
            }
        }
    
    def update_notification_settings(self, user_id: int, data: NotificationSettingsUpdate) -> Dict[str, Any]:
        """Update notification settings."""
        settings = self._get_or_create_settings(user_id)
        
        if data.channels is not None:
            settings.notification_channels = data.channels.model_dump()
        
        if data.modules is not None:
            settings.notification_modules = data.modules.model_dump()
        
        self.db.commit()
        self.db.refresh(settings)
        
        return self.get_notification_settings(user_id)
    
    # ==================== Security Settings ====================
    
    def change_password(self, user_id: int, data: ChangePasswordRequest) -> bool:
        """Change user password."""
        user = self._get_user(user_id)
        
        # Verify current password
        if not verify_password(data.current_password, user.password):
            raise UnauthorizedException("Current password is incorrect")
        
        # Block password reuse
        if verify_password(data.new_password, user.password):
            raise BadRequestException("New password must be different from your current password")
        
        if user.initial_password_hash and verify_password(data.new_password, user.initial_password_hash):
            raise BadRequestException(
                "This is the password your account was created with. Please choose a different password."
            )
        
        # Update password using hash_password
        user.password = hash_password(data.new_password)
        
        # Invalidate all refresh tokens after password change
        revoke_all_user_refresh_tokens(self.db, user_id)
        
        self.db.commit()
        
        logger.info(f"Password changed for user {user_id}")
        return True
    
    # ==================== Two-Factor Authentication ====================
    
    def setup_two_factor(self, user_id: int) -> TwoFASetupResponse:
        """Setup two-factor authentication with QR code."""
        settings = self._get_or_create_settings(user_id)
        
        if settings.two_factor_enabled:
            raise ConflictException("Two-factor authentication is already enabled")
        
        # Generate TOTP secret
        secret = pyotp.random_base32()
        
        # Get user email for QR code
        user = self._get_user(user_id)
        
        # Generate QR code
        totp = pyotp.TOTP(secret)
        provisioning_uri = totp.provisioning_uri(name=user.email, issuer_name="AI Forecast")
        
        # Generate QR code image
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(provisioning_uri)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        
        # Convert to base64
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        qr_code_base64 = base64.b64encode(buffered.getvalue()).decode()
        
        # Generate recovery codes (matching Figma format: 8K4P-2L9X)
        recovery_codes = []
        for _ in range(10):
            code = f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
            recovery_codes.append(code)
        
        # Store secret and recovery codes
        settings.two_factor_secret = secret
        settings.recovery_codes = recovery_codes
        
        self.db.commit()
        
        return TwoFASetupResponse(
            secret=secret,
            qr_code_url=f"data:image/png;base64,{qr_code_base64}",
            recovery_codes=recovery_codes
        )
    
    def enable_two_factor(self, user_id: int, data: Enable2FARequest) -> bool:
        """Enable two-factor authentication after verification."""
        settings = self._get_or_create_settings(user_id)
        
        if settings.two_factor_enabled:
            raise ConflictException("Two-factor authentication is already enabled")
        
        if not settings.two_factor_secret:
            raise BadRequestException("Two-factor authentication not set up. Please run setup first.")
        
        # Verify the code
        totp = pyotp.TOTP(settings.two_factor_secret)
        if not totp.verify(data.verification_code):
            raise BadRequestException("Invalid verification code")
        
        # Enable 2FA
        settings.two_factor_enabled = True
        settings.two_factor_enabled_at = datetime.utcnow()
        
        self.db.commit()
        
        logger.info(f"Two-factor authentication enabled for user {user_id}")
        return True
    
    def disable_two_factor(self, user_id: int, data: TwoFADisableConfirmRequest) -> bool:
        """Disable two-factor authentication with password confirmation."""
        settings = self._get_or_create_settings(user_id)
        
        if not settings.two_factor_enabled:
            raise ConflictException("Two-factor authentication is not enabled")
        
        # Verify password
        user = self._get_user(user_id)
        if not verify_password(data.password, user.password):
            raise UnauthorizedException("Password is incorrect")
        
        # Disable 2FA
        settings.two_factor_enabled = False
        settings.two_factor_secret = None
        settings.recovery_codes = []
        settings.two_factor_enabled_at = None
        
        self.db.commit()
        
        logger.info(f"Two-factor authentication disabled for user {user_id}")
        return True
    
    def verify_two_factor(self, user_id: int, data: Verify2FARequest) -> bool:
        """Verify a 2FA code."""
        settings = self._get_or_create_settings(user_id)
        
        if not settings.two_factor_secret:
            raise BadRequestException("Two-factor authentication not set up")
        
        totp = pyotp.TOTP(settings.two_factor_secret)
        return totp.verify(data.verification_code)
    
    def get_recovery_codes(self, user_id: int) -> RecoveryCodesResponse:
        """Get recovery codes (matching Figma display)."""
        settings = self._get_or_create_settings(user_id)
        
        if not settings.two_factor_enabled:
            raise BadRequestException("Two-factor authentication is not enabled")
        
        return RecoveryCodesResponse(codes=settings.recovery_codes or [])
    
    def regenerate_recovery_codes(self, user_id: int) -> RecoveryCodesResponse:
        """Regenerate recovery codes."""
        settings = self._get_or_create_settings(user_id)
        
        if not settings.two_factor_enabled:
            raise BadRequestException("Two-factor authentication is not enabled")
        
        # Generate new recovery codes
        recovery_codes = []
        for _ in range(10):
            code = f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
            recovery_codes.append(code)
        
        settings.recovery_codes = recovery_codes
        self.db.commit()
        
        logger.info(f"Recovery codes regenerated for user {user_id}")
        return RecoveryCodesResponse(codes=recovery_codes)
    
    def get_two_factor_status(self, user_id: int) -> Dict[str, Any]:
        """Get 2FA status."""
        settings = self._get_or_create_settings(user_id)
        
        return {
            "enabled": settings.two_factor_enabled,
            "enabled_at": settings.two_factor_enabled_at if settings.two_factor_enabled else None
        }
    
    # ==================== Session Management ====================
    
    def get_sessions(self, user_id: int) -> List[SessionDevice]:
        """Get all active sessions for a user (matching Figma table)."""
        sessions = self._get_active_sessions(user_id)
        
        result = []
        for session in sessions:
            # Determine device string format: "Chrome on Windows"
            device_str = f"{session.browser} on {session.os}" if session.browser and session.os else session.device or "Unknown Device"
            
            result.append(SessionDevice(
                device=device_str,
                browser=session.browser or "Unknown Browser",
                os=session.os or "Unknown OS",
                ip_address=session.ip_address or "Unknown IP",
                location=session.location or "Unknown Location",
                last_active_at=session.last_active_at,
                is_current=session.is_current,
                is_active=session.is_active,
                created_at=session.created_at,
                expires_at=session.expires_at
            ))
        
        return result
    
    def get_session_count(self, user_id: int) -> int:
        """Get count of active sessions."""
        return len(self._get_active_sessions(user_id))
    
    def sign_out_other_sessions(self, user_id: int, current_session_id: str) -> int:
        """Sign out all sessions except the current one."""
        # Find current session
        current_session = self._get_session_by_id(user_id, current_session_id)
        
        if not current_session:
            raise NotFoundException("Current session not found")
        
        # Mark all other sessions as inactive
        sessions_to_end = self.db.query(UserSession).filter(
            and_(
                UserSession.user_id == user_id,
                UserSession.is_active == True,
                UserSession.session_id != current_session_id
            )
        ).all()
        
        count = 0
        for session in sessions_to_end:
            session.is_active = False
            session.is_current = False
            count += 1
            
            # Also revoke associated refresh token
            if session.refresh_token_id:
                self.db.query(RefreshToken).filter(
                    RefreshToken.id == session.refresh_token_id
                ).update({"revoked": True})
        
        self.db.commit()
        
        logger.info(f"Signed out {count} other sessions for user {user_id}")
        return count
    
    def sign_out_session(self, user_id: int, session_id: str) -> bool:
        """Sign out a specific session."""
        session = self._get_session_by_id(user_id, session_id)
        
        if not session:
            raise NotFoundException("Session not found")
        
        if session.is_current:
            raise BadRequestException("Cannot sign out current session")
        
        session.is_active = False
        
        # Revoke associated refresh token
        if session.refresh_token_id:
            self.db.query(RefreshToken).filter(
                RefreshToken.id == session.refresh_token_id
            ).update({"revoked": True})
        
        self.db.commit()
        
        logger.info(f"Session {session_id} signed out for user {user_id}")
        return True
    
    def update_last_active(self, user_id: int, session_id: str) -> None:
        """Update last active timestamp for a session."""
        session = self._get_session_by_id(user_id, session_id)
        
        if session:
            session.last_active_at = datetime.utcnow()
            self.db.commit()
    
    def cleanup_expired_sessions(self) -> int:
        """Clean up expired sessions."""
        expired = self.db.query(UserSession).filter(
            UserSession.expires_at < datetime.utcnow()
        ).all()
        
        count = 0
        for session in expired:
            session.is_active = False
            if session.refresh_token_id:
                self.db.query(RefreshToken).filter(
                    RefreshToken.id == session.refresh_token_id
                ).update({"revoked": True})
            count += 1
        
        self.db.commit()
        
        if count > 0:
            logger.info(f"Cleaned up {count} expired sessions")
        
        return count
    
    # ==================== Session Timeout Alerts ====================
    
    def get_session_timeout_alerts(self, user_id: int) -> bool:
        """Get session timeout alerts preference."""
        settings = self._get_or_create_settings(user_id)
        return settings.session_timeout_alerts
    
    def update_session_timeout_alerts(self, user_id: int, enabled: bool) -> bool:
        """Update session timeout alerts preference."""
        settings = self._get_or_create_settings(user_id)
        settings.session_timeout_alerts = enabled
        self.db.commit()
        return enabled
    
    # ==================== Complete Settings ====================
    
    def get_all_settings(self, user_id: int) -> Dict[str, Any]:
        """Get all settings for a user."""
        profile = self.get_profile(user_id)
        preferences = self.get_preferences(user_id)
        notifications = self.get_notification_settings(user_id)
        security = self.get_two_factor_status(user_id)
        sessions = self.get_sessions(user_id)
        
        return {
            "profile": profile,
            "preferences": preferences,
            "notifications": notifications,
            "security": security,
            "sessions": [s.model_dump() for s in sessions]
        }