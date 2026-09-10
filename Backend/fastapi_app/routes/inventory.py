# fastapi_app/routes/inventory.py
"""
Inventory Router - Simplified endpoints matching Figma.
"""
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from fastapi_app.core.dependencies import get_current_user, require_permission_dep
from fastapi_app.db.session import get_db
from fastapi_app.models.auth_model import User
from fastapi_app.schemas.inventory_schema import (
    InventoryDashboardResponse,
    UpdateStockRequest,
    UpdateStockResponse,
    ManualTransferRequest,
    TransferLogResponse,
)
from fastapi_app.services.inventory.dashboard_service import InventoryDashboardService
from fastapi_app.services.inventory.inventory_update_service import InventoryUpdateService
from fastapi_app.services.inventory.export_service import InventoryExportService
from fastapi_app.services.inventory.transfer_optimization_service import TransferOptimizationService


router = APIRouter(prefix="/api/inventory", tags=["Inventory"])


# ============================================================================
# DASHBOARD
# ============================================================================

@router.get("/dashboard", response_model=InventoryDashboardResponse)
def get_inventory_dashboard(
    current_user: User = Depends(require_permission_dep("inventory:read")),
    db: Session = Depends(get_db),
):
    """Get the complete inventory dashboard in one request."""
    try:
        return InventoryDashboardService.get_dashboard_data(db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error retrieving dashboard: {str(e)}")


# ============================================================================
# ALERTS - Using central Alert system with proper inventory category filtering
# ============================================================================

@router.get("/alerts")
def get_inventory_alerts(
    is_read: Optional[bool] = None,
    severity: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_permission_dep("inventory:read")),
    db: Session = Depends(get_db),
):
    """
    Get inventory-related alerts from the central Alert system.
    Filtered by inventory-related categories.
    """
    from fastapi_app.models.alert_model import Alert, AlertCategory, AlertSeverity
    
    # Build query
    query = db.query(Alert)
    
    # Filter by inventory-related categories
    inventory_categories = [
        AlertCategory.INVENTORY,
        AlertCategory.REORDER,
        AlertCategory.EXCESS_STOCK,
        AlertCategory.TRANSFER,
    ]
    query = query.filter(Alert.category.in_(inventory_categories))
    
    # Filter by severity - handle both string and enum values
    if severity is not None:
        # Try to match enum by value (lowercase strings like "critical", "high")
        try:
            # AlertSeverity values are lowercase strings
            severity_enum = AlertSeverity(severity.lower())
            query = query.filter(Alert.severity == severity_enum)
        except ValueError:
            # If not a valid enum value, try to match by name (uppercase)
            try:
                severity_enum = AlertSeverity[severity.upper()]
                query = query.filter(Alert.severity == severity_enum)
            except KeyError:
                # Invalid severity, ignore filter
                pass
    
    if is_read is not None:
        query = query.filter(Alert.is_read == is_read)
    
    # Get total and unread counts
    total = query.count()
    unread = query.filter(Alert.is_read == False).count()
    
    # Apply pagination
    items = query.order_by(Alert.created_at.desc()).offset(offset).limit(limit).all()
    
    return {
        "total": total,
        "unread": unread,
        "items": items,
    }


@router.post("/alerts/{alert_id}/mark-read")
def mark_alert_read(
    alert_id: int,
    current_user: User = Depends(require_permission_dep("inventory:write")),
    db: Session = Depends(get_db),
):
    """Mark an alert as read using the central Alert system."""
    from fastapi_app.services.alerts.alert_service import AlertService
    
    return AlertService.mark_as_read(db=db, alert_id=alert_id)


# ============================================================================
# UPDATE STOCK
# ============================================================================

@router.post("/update-stock", response_model=UpdateStockResponse)
def update_stock(
    request: UpdateStockRequest,
    current_user: User = Depends(require_permission_dep("inventory:write")),
    db: Session = Depends(get_db),
):
    """Update inventory stock level."""
    result = InventoryUpdateService.update_stock(
        db=db,
        sku=request.sku,
        warehouse=request.warehouse,
        new_quantity=request.new_quantity,
        reason=request.reason,
        user_id=current_user.id,
    )
    
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    
    return result


# ============================================================================
# EXPORT
# ============================================================================

@router.get("/export")
def export_inventory_report(
    format: str = Query("csv", pattern="^(csv|excel|pdf)$"),
    current_user: User = Depends(require_permission_dep("inventory:read")),
    db: Session = Depends(get_db),
):
    """Export inventory report."""
    try:
        return InventoryExportService.export_inventory_report(db, format)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ============================================================================
# TRANSFERS
# ============================================================================

@router.post("/transfers/{transfer_id}/approve")
def approve_transfer_recommendation(
    transfer_id: int,
    current_user: User = Depends(require_permission_dep("inventory:write")),
    db: Session = Depends(get_db),
):
    """Approve and execute a warehouse stock transfer recommendation."""
    result = TransferOptimizationService.approve_transfer(
        db=db, 
        transfer_id=transfer_id,
        user_id=current_user.id
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/transfers")
def create_manual_stock_transfer(
    request: ManualTransferRequest,
    current_user: User = Depends(require_permission_dep("inventory:write")),
    db: Session = Depends(get_db),
):
    """Manually create and execute a stock transfer between warehouses."""
    result = TransferOptimizationService.create_manual_transfer(
        db=db,
        sku=request.sku,
        from_warehouse=request.from_warehouse,
        to_warehouse=request.to_warehouse,
        quantity=request.quantity,
        priority=request.priority
    )
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/transfers", response_model=List[TransferLogResponse])
def get_stock_transfers_list(
    status: Optional[str] = None,
    current_user: User = Depends(require_permission_dep("inventory:read")),
    db: Session = Depends(get_db),
):
    """Get the log history of warehouse stock transfers."""
    transfers = TransferOptimizationService.get_transfers(db, status)
    
    # Convert to response model
    return [
        TransferLogResponse(
            id=t.id,
            sku=t.sku,
            from_warehouse=t.from_warehouse,
            to_warehouse=t.to_warehouse,
            transfer_quantity=t.transfer_quantity,
            priority=t.priority,
            status=t.status,
            created_at=t.created_at,
        )
        for t in transfers
    ]