# fastapi_app/models/settings_model.py
"""
Settings models for user preferences and application settings.
"""
from sqlalchemy import Column, String, Boolean, JSON, ForeignKey, DateTime, Integer, Text
from sqlalchemy.orm import relationship
from datetime import datetime

from fastapi_app.db.session import Base


class UserSettings(Base):
    """User-specific settings and preferences matching the Figma design."""
    
    __tablename__ = "user_settings"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    
    # Profile settings (matches "AM" section)
    display_name = Column(String(255), nullable=True)  # Alexander Morrison
    
    # Preferences (matches General tab)
    language = Column(String(50), default="English")
    timezone = Column(String(100), default="UTC -05:00 Eastern Time (ET)")
    date_format = Column(String(20), default="mm/dd/yyyy")
    default_landing_page = Column(String(100), default="Dashboard")
    use_24hour_time = Column(Boolean, default=False)  # 24-hour time format toggle
    dark_mode = Column(Boolean, default=False)  # Dark mode toggle
    
    # Notification channels (matches Notifications tab)
    notification_channels = Column(JSON, default={
        "email": True,
        "in_app": True,
        "push": False
    })
    
    # Notification modules (matches "Notify me about" section)
    notification_modules = Column(JSON, default={
        "data_integration": True,
        "forecasting_engine": True,
        "recommendation_engine": True,
        "simulation_engine": True,
        "inventory_optimization": True,
        "alerts": True,
        "reports": True
    })
    
    # Security preferences (matches Security tab)
    session_timeout_alerts = Column(Boolean, default=True)  # Session timeout alerts toggle
    
    # Two-factor authentication (matches 2FA flow)
    two_factor_enabled = Column(Boolean, default=False)
    two_factor_secret = Column(String(255), nullable=True)
    recovery_codes = Column(JSON, default=[])  # Recovery codes for 2FA
    two_factor_enabled_at = Column(DateTime, nullable=True)
    
    # Avatar/image (matches "Edit photos" section)
    avatar_url = Column(String(500), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    user = relationship("User", back_populates="settings")
    
    def __repr__(self):
        return f"<UserSettings(user_id={self.user_id})>"


class UserSession(Base):
    """User session management matching the Figma session list."""
    
    __tablename__ = "user_sessions"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    # Session details (matches Device & Browser columns)
    session_id = Column(String(255), nullable=False, unique=True, index=True)
    device = Column(String(255), nullable=True)  # e.g., "Chrome on Windows"
    browser = Column(String(100), nullable=True)  # e.g., "Chrome"
    os = Column(String(100), nullable=True)  # e.g., "Windows"
    ip_address = Column(String(45), nullable=True)  # e.g., "103.24.18.16"
    location = Column(String(255), nullable=True)  # e.g., "Dallas, United States"
    user_agent = Column(Text, nullable=True)
    
    # Token info
    refresh_token_id = Column(Integer, ForeignKey("refresh_tokens.id"), nullable=True)
    
    # Status (matches "Manage" column)
    is_active = Column(Boolean, default=True)
    is_current = Column(Boolean, default=False)  # "Current" label
    expires_at = Column(DateTime, nullable=False)
    last_active_at = Column(DateTime, default=datetime.utcnow)  # "Active now", "2 hours ago", etc.
    
    # Timestamps
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    user = relationship("User", back_populates="sessions")
    refresh_token = relationship("RefreshToken", backref="session")
    
    def __repr__(self):
        return f"<UserSession(user_id={self.user_id}, device={self.device})>"