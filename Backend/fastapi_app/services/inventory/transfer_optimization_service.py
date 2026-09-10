#fastapi_app/services/inventory/transfer_optimization_service.py
"""
Transfer Optimization Service
-----------------------------
Forecast-aware inventory transfer recommendations.
"""

from typing import List, Dict, Any, Tuple, Optional
import logging

from sqlalchemy.orm import Session

from fastapi_app.models.inventory_model import (
    WarehouseInventory,
    InventorySKU,
    InventoryTransfer,
)

from fastapi_app.services.inventory.inventory_data_service import (
    InventoryDataService,
)

# IMPORTANT: Use the central Alert system
from fastapi_app.services.alerts.alert_service import AlertService
from fastapi_app.schemas.alert_schema import AlertCreate
from fastapi_app.models.alert_model import AlertSeverity, AlertCategory

from fastapi_app.services.notifications.notification_service import (
    NotificationService,
)
from fastapi_app.models.notification_model import NotificationPriority

from fastapi_app.services.websocket.websocket_manager import manager


logger = logging.getLogger(__name__)


class TransferOptimizationService:
    """Optimize inventory redistribution between warehouses."""

    @staticmethod
    def generate_transfer_recommendations(
        db: Session,
    ) -> List[Dict[str, Any]]:

        excess_by_sku, shortage_by_sku = (
            TransferOptimizationService
            ._identify_excess_and_shortage(db)
        )

        transfers = []

        for sku, excess_list in excess_by_sku.items():

            shortage_list = shortage_by_sku.get(sku, [])

            if not shortage_list:
                continue

            sku_record = (
                db.query(InventorySKU)
                .filter(InventorySKU.sku == sku)
                .first()
            )

            product_name = (
                sku_record.description
                if sku_record
                else sku
            )

            for excess in excess_list:

                for shortage in shortage_list:

                    if (
                        excess["warehouse"]
                        == shortage["warehouse"]
                    ):
                        continue

                    transfer_quantity = min(
                        excess["excess_quantity"],
                        shortage["shortage_quantity"],
                    )

                    transfer_quantity = round(
                        transfer_quantity,
                        2,
                    )

                    if transfer_quantity <= 0:
                        continue

                    if transfer_quantity < 5:
                        continue

                    if transfer_quantity > 100:
                        priority = "high"

                    elif transfer_quantity > 50:
                        priority = "medium"

                    else:
                        priority = "low"

                    # IMPORTANT:
                    # No InventoryTransfer is created here.
                    # This method is read-only.

                    transfers.append({
                        "sku": sku,
                        "product_name": product_name,
                        "quantity": transfer_quantity,
                        "from_warehouse": excess["warehouse"],
                        "to_warehouse": shortage["warehouse"],
                        "priority": priority,
                        "status": "recommended",
                    })

        return transfers

    @staticmethod
    def _identify_excess_and_shortage(
        db: Session,
    ) -> Tuple[Dict[str, List], Dict[str, List]]:

        excess_by_sku: Dict[str, List] = {}
        shortage_by_sku: Dict[str, List] = {}

        all_inventory = (
            db.query(WarehouseInventory)
            .all()
        )

        for inventory in all_inventory:

            forecast = (
                InventoryDataService.get_forecast_demand(
                    db=db,
                    sku=inventory.sku,
                    warehouse=inventory.warehouse,
                )
            )

            if not forecast["available"]:
                continue

            sku = inventory.sku

            avg_daily_demand = (
                forecast["average_daily_demand"]
            )

            sku_record = (
                db.query(InventorySKU)
                .filter(
                    InventorySKU.sku == sku
                )
                .first()
            )

            if not sku_record:
                continue

            lead_time_days = max(
                int(sku_record.lead_time_days or 0),
                0,
            )

            safety_stock = float(
                inventory.safety_stock or 0
            )

            required_stock = (
                avg_daily_demand
                * lead_time_days
                + safety_stock
            )

            current_stock = float(
                inventory.current_stock or 0
            )

            surplus = max(
                current_stock - required_stock,
                0,
            )

            shortage = max(
                required_stock - current_stock,
                0,
            )

            if surplus > 0:

                excess_by_sku.setdefault(
                    sku,
                    [],
                ).append({
                    "warehouse": inventory.warehouse,
                    "excess_quantity": surplus,
                })

            if shortage > 0:

                shortage_by_sku.setdefault(
                    sku,
                    [],
                ).append({
                    "warehouse": inventory.warehouse,
                    "shortage_quantity": shortage,
                })

        return (
            excess_by_sku,
            shortage_by_sku,
        )

    @staticmethod
    def approve_transfer(
        db: Session,
        transfer_id: int,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:

        transfer = (
            db.query(InventoryTransfer)
            .filter(
                InventoryTransfer.id == transfer_id
            )
            .first()
        )

        if not transfer:
            return {
                "error":
                    "Transfer recommendation not found"
            }

        if transfer.status != "pending":
            return {
                "error":
                    f"Transfer is already {transfer.status}"
            }

        if transfer.from_warehouse == transfer.to_warehouse:
            return {
                "error":
                    "Source and target warehouse cannot be the same"
            }

        if transfer.transfer_quantity <= 0:
            return {
                "error":
                    "Transfer quantity must be greater than zero"
            }

        source_inventory = (
            db.query(WarehouseInventory)
            .filter(
                WarehouseInventory.sku == transfer.sku,
                WarehouseInventory.warehouse
                == transfer.from_warehouse,
            )
            .with_for_update()
            .first()
        )

        target_inventory = (
            db.query(WarehouseInventory)
            .filter(
                WarehouseInventory.sku == transfer.sku,
                WarehouseInventory.warehouse
                == transfer.to_warehouse,
            )
            .with_for_update()
            .first()
        )

        if not source_inventory:
            return {
                "error":
                    f"Source inventory not found for SKU "
                    f"{transfer.sku} in "
                    f"{transfer.from_warehouse}"
            }

        if source_inventory.current_stock < transfer.transfer_quantity:
            return {
                "error":
                    f"Insufficient stock in "
                    f"{transfer.from_warehouse}. "
                    f"Current stock: "
                    f"{source_inventory.current_stock}"
            }

        if not target_inventory:

            target_inventory = WarehouseInventory(
                sku=transfer.sku,
                warehouse=transfer.to_warehouse,
                region=source_inventory.region,
                current_stock=0.0,
                safety_stock=source_inventory.safety_stock,
                reorder_point=source_inventory.reorder_point,
                inventory_value=0.0,
            )

            db.add(target_inventory)
            db.flush()

        # Use the central stock mutation logic.
        from fastapi_app.services.inventory.inventory_update_service import (
            InventoryUpdateService,
        )

        # Apply source stock change (OUT)
        source_result = InventoryUpdateService._apply_stock_change(
            db=db,
            inventory=source_inventory,
            new_quantity=(
                source_inventory.current_stock
                - transfer.transfer_quantity
            ),
            reason="transfer_out",
            user_id=user_id,
        )

        # Apply target stock change (IN)
        target_result = InventoryUpdateService._apply_stock_change(
            db=db,
            inventory=target_inventory,
            new_quantity=(
                target_inventory.current_stock
                + transfer.transfer_quantity
            ),
            reason="transfer_in",
            user_id=user_id,
        )

        transfer.status = "completed"

        try:
            db.commit()

        except Exception:
            db.rollback()
            raise

        # -------------------------------------------------
        # Post-commit: Central Alert
        # -------------------------------------------------

        try:
            AlertService.create_alert(
                db=db,
                payload=AlertCreate(
                    title=f"Transfer Completed: {transfer.sku}",
                    message=(
                        f"Stock transfer for SKU {transfer.sku} completed. "
                        f"Moved {transfer.transfer_quantity:.2f} units "
                        f"from {transfer.from_warehouse} to {transfer.to_warehouse}."
                    ),
                    severity=AlertSeverity.LOW,
                    category=AlertCategory.TRANSFER,
                    sku=transfer.sku,
                    warehouse=transfer.to_warehouse,
                )
            )

        except Exception:
            logger.exception(
                "Transfer alert creation failed"
            )

        # -------------------------------------------------
        # Post-commit: Notification
        # -------------------------------------------------

        if user_id:
            try:
                NotificationService.create_system_notification(
                    db=db,
                    user_id=user_id,
                    title=f"Transfer Completed: {transfer.sku}",
                    message=(
                        f"Transfer of {transfer.transfer_quantity:.2f} units "
                        f"from {transfer.from_warehouse} to {transfer.to_warehouse} "
                        f"for SKU {transfer.sku} has been completed."
                    ),
                    priority=NotificationPriority.MEDIUM,
                )
            except Exception:
                logger.exception("Transfer notification failed")

        # -------------------------------------------------
        # Post-commit: WebSocket
        # -------------------------------------------------

        try:
            manager.run_async(
                manager.broadcast(
                    message={
                        "type": "transfer_completed",
                        "sku": transfer.sku,
                        "from_warehouse": transfer.from_warehouse,
                        "to_warehouse": transfer.to_warehouse,
                        "quantity": transfer.transfer_quantity,
                        "timestamp": datetime.utcnow().isoformat(),
                    }
                )
            )
        except Exception:
            logger.exception("Transfer WebSocket broadcast failed")

        return {
            "success": True,
            "transfer_id": transfer.id,
            "sku": transfer.sku,
            "from_warehouse": transfer.from_warehouse,
            "to_warehouse": transfer.to_warehouse,
            "quantity": transfer.transfer_quantity,
            "status": "completed",
        }

    @staticmethod
    def create_manual_transfer(
        db: Session,
        sku: str,
        from_warehouse: str,
        to_warehouse: str,
        quantity: float,
        priority: str,
    ) -> Dict[str, Any]:

        if from_warehouse == to_warehouse:
            return {
                "error":
                    "Source and target warehouse cannot be the same"
            }

        if quantity <= 0:
            return {
                "error":
                    "Transfer quantity must be greater than zero"
            }

        sku_record = (
            db.query(InventorySKU)
            .filter(
                InventorySKU.sku == sku
            )
            .first()
        )

        if not sku_record:
            return {
                "error":
                    f"SKU {sku} not found"
            }

        source_inventory = (
            db.query(WarehouseInventory)
            .filter(
                WarehouseInventory.sku == sku,
                WarehouseInventory.warehouse
                == from_warehouse,
            )
            .first()
        )

        if not source_inventory:
            return {
                "error":
                    f"Source inventory not found for "
                    f"{sku} in {from_warehouse}"
            }

        if source_inventory.current_stock < quantity:
            return {
                "error":
                    "Insufficient source inventory"
            }

        transfer = InventoryTransfer(
            sku=sku,
            from_warehouse=from_warehouse,
            to_warehouse=to_warehouse,
            transfer_quantity=quantity,
            priority=priority,
            status="pending",
        )

        db.add(transfer)

        try:
            db.commit()
            db.refresh(transfer)

        except Exception:
            db.rollback()
            raise

        # -------------------------------------------------
        # Create central alert for pending transfer
        # -------------------------------------------------

        try:
            AlertService.create_alert(
                db=db,
                payload=AlertCreate(
                    title=f"Transfer Pending: {sku}",
                    message=(
                        f"Manual transfer for SKU {sku} is pending approval. "
                        f"{quantity:.2f} units from {from_warehouse} to {to_warehouse}."
                    ),
                    severity=AlertSeverity.MEDIUM,
                    category=AlertCategory.TRANSFER,
                    sku=sku,
                    warehouse=to_warehouse,
                )
            )

        except Exception:
            logger.exception(
                "Transfer alert creation failed"
            )

        # -------------------------------------------------
        # Notification for pending transfer
        # -------------------------------------------------

        try:
            NotificationService.create_system_notification(
                db=db,
                user_id=None,  # System notification
                title=f"Transfer Pending: {sku}",
                message=(
                    f"A manual transfer for SKU {sku} is pending approval. "
                    f"{quantity:.2f} units from {from_warehouse} to {to_warehouse}."
                ),
                priority=NotificationPriority.MEDIUM,
            )
        except Exception:
            logger.exception("Transfer pending notification failed")

        return {
            "success": True,
            "transfer_id": transfer.id,
            "sku": transfer.sku,
            "from_warehouse": transfer.from_warehouse,
            "to_warehouse": transfer.to_warehouse,
            "quantity": transfer.transfer_quantity,
            "priority": transfer.priority,
            "status": transfer.status,
        }

    @staticmethod
    def get_transfers(
        db: Session,
        status: str = None,
    ) -> List[InventoryTransfer]:

        query = db.query(InventoryTransfer)

        if status:
            query = query.filter(
                InventoryTransfer.status == status
            )

        return (
            query
            .order_by(
                InventoryTransfer.created_at.desc()
            )
            .all()
        )


# Add datetime import
from datetime import datetime