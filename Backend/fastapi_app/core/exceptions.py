# fastapi_app/core/exceptions.py
"""
Custom exceptions for the application.
"""

class AppException(Exception):
    """Base exception for application errors."""
    pass


class NotFoundException(AppException):
    """Exception for when a resource is not found."""
    pass


class BadRequestException(AppException):
    """Exception for bad requests."""
    pass


class UnauthorizedException(AppException):
    """Exception for unauthorized access."""
    pass


class ConflictException(AppException):
    """Exception for conflicts (e.g., duplicate resource)."""
    pass


class ForbiddenException(AppException):
    """Exception for forbidden access."""
    pass


class ValidationException(AppException):
    """Exception for validation errors."""
    pass