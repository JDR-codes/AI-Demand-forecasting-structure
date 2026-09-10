# fastapi_app/services/inventory/inventory_update_service.py
"""
Central Inventory Update Service
--------------------------------
All current_stock modifications must pass through this service.
"""

from typing import Optional, Dict, Any
from datetime import datetime
import logging

from sqlalchemy.orm import Session

from fastapi_app.models.inventory_model import (
    WarehouseInventory,
    InventorySKU,
    InventoryHistory,
    InventoryMovement,
)

# IMPORTANT: Use the central Alert system
from fastapi_app.services.alerts.alert_service import AlertService
from fastapi_app.schemas.alert_schema import AlertCreate
from fastapi_app.models.alert_model import AlertSeverity, AlertCategory

from fastapi_app.services.notifications.notification_service import (
    NotificationService,
)

from fastapi_app.models.notification_model import (
    NotificationType,
    NotificationPriority,
)

from fastapi_app.services.websocket.websocket_manager import (
    manager,
)


logger = logging.getLogger(__name__)


class InventoryUpdateService:
    """Central service for all inventory stock mutations."""

    @staticmethod
    def _apply_stock_change(
        db: Session,
        inventory: WarehouseInventory,
        new_quantity: float,
        reason: str,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Apply stock change without committing.

        This is intentionally private.

        Used by:
            update_stock()
            transfer approval
        """

        if new_quantity < 0:
            raise ValueError(
                "Cannot set negative inventory"
            )

        old_quantity = float(
            inventory.current_stock or 0
        )

        new_quantity = float(new_quantity)

        change_amount = (
            new_quantity - old_quantity
        )

        inventory.current_stock = new_quantity
        inventory.updated_at = datetime.utcnow()

        sku_record = (
            db.query(InventorySKU)
            .filter(
                InventorySKU.sku == inventory.sku
            )
            .first()
        )

        if sku_record:
            inventory.inventory_value = round(
                new_quantity
                * float(sku_record.unit_cost or 0),
                2,
            )

        # -------------------------------------------------
        # History
        # -------------------------------------------------

        db.add(
            InventoryHistory(
                sku=inventory.sku,
                warehouse=inventory.warehouse,
                old_stock=old_quantity,
                new_stock=new_quantity,
                change_amount=change_amount,
                reason=reason,
                user_id=user_id,
            )
        )

        # -------------------------------------------------
        # Movement
        # -------------------------------------------------

        if change_amount > 0:
            movement_type = "IN"
            movement_quantity = change_amount

        elif change_amount < 0:
            movement_type = "OUT"
            movement_quantity = abs(change_amount)

        else:
            movement_type = "ADJUSTMENT"
            movement_quantity = 0.0

        if movement_quantity > 0:

            db.add(
                InventoryMovement(
                    sku=inventory.sku,
                    warehouse=inventory.warehouse,
                    movement_type=movement_type,
                    quantity=movement_quantity,
                    created_by=user_id,
                )
            )

        return {
            "sku": inventory.sku,
            "warehouse": inventory.warehouse,
            "old_quantity": old_quantity,
            "new_quantity": new_quantity,
            "change": change_amount,
            "inventory_value": inventory.inventory_value,
        }

    @staticmethod
    def _evaluate_and_create_alerts(
        db: Session,
        sku: str,
        warehouse: str,
        current_stock: float,
        reorder_point: Optional[float] = None,
        safety_stock: Optional[float] = None,
    ) -> None:
        """
        Evaluate inventory conditions and create central alerts.

        Uses only actual persisted values - NO fabricated fallbacks.
        """
        from fastapi_app.models.inventory_model import WarehouseInventory

        inventory = db.query(WarehouseInventory).filter(
            WarehouseInventory.sku == sku,
            WarehouseInventory.warehouse == warehouse
        ).first()

        if not inventory:
            return

        # Use provided values, fall back to persisted values, but NEVER fabricate
        reorder_point = reorder_point if reorder_point is not None else inventory.reorder_point
        safety_stock = safety_stock if safety_stock is not None else inventory.safety_stock

        # If no reorder point or safety stock is set, we cannot evaluate risk
        if reorder_point is None or safety_stock is None:
            return

        # -------------------------------------------------
        # Critical Stock Alert
        # -------------------------------------------------
        if current_stock <= reorder_point * 0.5:
            AlertService.create_alert(
                db=db,
                payload=AlertCreate(
                    title=f"Critical Stock: {sku}",
                    message=(
                        f"SKU {sku} in warehouse '{warehouse}' is critically low. "
                        f"Current stock: {current_stock:.2f}. "
                        f"Reorder point: {reorder_point:.2f}. "
                        f"Safety stock: {safety_stock:.2f}."
                    ),
                    severity=AlertSeverity.CRITICAL,
                    category=AlertCategory.INVENTORY,
                    sku=sku,
                    warehouse=warehouse,
                    region=inventory.region,
                )
            )

        # -------------------------------------------------
        # Low Stock / Reorder Alert
        # -------------------------------------------------
        elif current_stock <= reorder_point:
            AlertService.create_alert(
                db=db,
                payload=AlertCreate(
                    title=f"Low Stock: {sku}",
                    message=(
                        f"SKU {sku} in warehouse '{warehouse}' is below reorder point. "
                        f"Current stock: {current_stock:.2f}. "
                        f"Reorder point: {reorder_point:.2f}. "
                        f"Safety stock: {safety_stock:.2f}."
                    ),
                    severity=AlertSeverity.HIGH,
                    category=AlertCategory.REORDER,
                    sku=sku,
                    warehouse=warehouse,
                    region=inventory.region,
                )
            )

        # -------------------------------------------------
        # Excess Stock Alert (only if forecast data exists)
        # -------------------------------------------------
        from fastapi_app.services.inventory.inventory_data_service import (
            InventoryDataService,
        )

        forecast = InventoryDataService.get_forecast_demand(
            db=db,
            sku=sku,
            warehouse=warehouse,
            days=30,
        )

        # Only evaluate excess if forecast is available
        if forecast["available"]:
            forecast_30_day = forecast["total_demand"]
            excess_threshold = forecast_30_day * 1.5 + safety_stock

            if current_stock > excess_threshold:
                excess_quantity = current_stock - excess_threshold

                AlertService.create_alert(
                    db=db,
                    payload=AlertCreate(
                        title=f"Excess Stock: {sku}",
                        message=(
                            f"SKU {sku} in warehouse '{warehouse}' has excess inventory. "
                            f"Current stock: {current_stock:.2f}. "
                            f"Excess over threshold: {excess_quantity:.2f}. "
                            f"30-day forecast demand: {forecast_30_day:.2f}."
                        ),
                        severity=AlertSeverity.MEDIUM,
                        category=AlertCategory.EXCESS_STOCK,
                        sku=sku,
                        warehouse=warehouse,
                        region=inventory.region,
                    )
                )

    @staticmethod
    def update_stock(
        db: Session,
        sku: str,
        warehouse: str,
        new_quantity: float,
        reason: str,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Public stock update operation.

        This is the main entry point for manual inventory updates.
        """

        if new_quantity < 0:
            return {
                "error":
                    "Cannot set negative inventory"
            }

        inventory = (
            db.query(WarehouseInventory)
            .filter(
                WarehouseInventory.sku == sku,
                WarehouseInventory.warehouse == warehouse,
            )
            .with_for_update()
            .first()
        )

        if not inventory:
            return {
                "error":
                    f"Inventory not found for SKU {sku} "
                    f"in warehouse {warehouse}"
            }

        try:

            result = (
                InventoryUpdateService
                ._apply_stock_change(
                    db=db,
                    inventory=inventory,
                    new_quantity=new_quantity,
                    reason=reason,
                    user_id=user_id,
                )
            )

            db.commit()

            db.refresh(inventory)

        except Exception as exc:

            db.rollback()

            logger.exception(
                "Inventory update failed"
            )

            return {
                "error":
                    f"Inventory update failed: {str(exc)}"
            }

        # -------------------------------------------------
        # Post-commit: Evaluate and create central alerts
        # -------------------------------------------------

        try:
            InventoryUpdateService._evaluate_and_create_alerts(
                db=db,
                sku=sku,
                warehouse=warehouse,
                current_stock=new_quantity,
                reorder_point=inventory.reorder_point,
                safety_stock=inventory.safety_stock,
            )

        except Exception:
            logger.exception(
                "Inventory alert evaluation failed"
            )

        # -------------------------------------------------
        # User notification
        # -------------------------------------------------

        if user_id:

            try:

                NotificationService.create_system_notification(
                    db=db,
                    user_id=user_id,
                    title="Inventory Updated",
                    message=(
                        f"Inventory for SKU {sku} "
                        f"in {warehouse} changed from "
                        f"{result['old_quantity']} to "
                        f"{result['new_quantity']}."
                    ),
                    priority=NotificationPriority.MEDIUM,
                )

            except Exception:
                logger.exception(
                    "Inventory notification failed"
                )

        # -------------------------------------------------
        # Dashboard WebSocket
        # -------------------------------------------------

        try:

            manager.run_async(
                manager.send_to_user(
                    user_id=user_id,
                    message={
                        "type": "inventory_updated",
                        "sku": sku,
                        "warehouse": warehouse,
                        "old_quantity":
                            result["old_quantity"],
                        "new_quantity":
                            result["new_quantity"],
                        "change":
                            result["change"],
                        "reason": reason,
                        "timestamp":
                            datetime.utcnow().isoformat(),
                    },
                )
            )

        except Exception:
            logger.exception(
                "Inventory WebSocket update failed"
            )

        return {
            "success": True,
            **result,
            "message":
                "Inventory updated successfully",
        }