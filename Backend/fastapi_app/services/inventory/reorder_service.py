# fastapi_app/services/inventory/reorder_service.py
"""
Reorder Service
---------------
Calculates reorder points from actual forecast demand.
"""

from typing import Dict, Any

from sqlalchemy.orm import Session

from fastapi_app.models.inventory_model import (
    WarehouseInventory,
    InventorySKU,
    ReorderPoint,
)

from fastapi_app.services.inventory.inventory_data_service import (
    InventoryDataService,
)


class ReorderService:
    """Calculate reorder points using forecast demand."""

    @staticmethod
    def batch_calculate_reorder_points(
        db: Session,
    ) -> Dict[str, Any]:
        """
        Calculate reorder points for all warehouse/SKU combinations.

        Formula:

            lead_time_demand =
                average_daily_forecast * lead_time_days

            reorder_point =
                lead_time_demand + safety_stock

        Also persists calculated values to WarehouseInventory.reorder_point
        and ReorderPoint table.
        """

        inventories = (
            db.query(WarehouseInventory)
            .join(
                InventorySKU,
                WarehouseInventory.sku == InventorySKU.sku,
            )
            .all()
        )

        results = []

        for inventory in inventories:

            sku_record = inventory.inventory_sku

            if not sku_record:
                continue

            forecast = InventoryDataService.get_forecast_demand(
                db=db,
                sku=inventory.sku,
                warehouse=inventory.warehouse,
            )

            # No forecast means Inventory cannot safely calculate
            # a dynamic reorder point.
            if not forecast["available"]:
                continue

            avg_daily_demand = forecast["average_daily_demand"]

            lead_time_days = max(
                int(sku_record.lead_time_days or 0),
                0,
            )

            safety_stock = float(
                inventory.safety_stock or 0
            )

            lead_time_demand = (
                avg_daily_demand * lead_time_days
            )

            reorder_point = (
                lead_time_demand + safety_stock
            )

            current_stock = float(
                inventory.current_stock or 0
            )

            # -------------------------------------------------
            # PERSIST to WarehouseInventory.reorder_point
            # -------------------------------------------------
            inventory.reorder_point = round(reorder_point, 2)

            # -------------------------------------------------
            # PERSIST to ReorderPoint snapshot table
            # -------------------------------------------------
            existing_reorder = db.query(ReorderPoint).filter(
                ReorderPoint.sku == inventory.sku,
                ReorderPoint.warehouse == inventory.warehouse,
            ).first()

            if existing_reorder:
                existing_reorder.avg_daily_demand = avg_daily_demand
                existing_reorder.lead_time_days = lead_time_days
                existing_reorder.safety_stock = safety_stock
                existing_reorder.reorder_point_value = round(reorder_point, 2)
                existing_reorder.current_stock = current_stock
                existing_reorder.reorder_status = (
                    "URGENT_ORDER_NOW" if current_stock <= reorder_point * 0.5
                    else "PLANNED_REORDER" if current_stock <= reorder_point
                    else "SAFE"
                )
                if avg_daily_demand > 0:
                    existing_reorder.days_until_stockout = int(
                        current_stock / avg_daily_demand
                    )
                else:
                    existing_reorder.days_until_stockout = None
            else:
                db.add(ReorderPoint(
                    sku=inventory.sku,
                    warehouse=inventory.warehouse,
                    avg_daily_demand=avg_daily_demand,
                    lead_time_days=lead_time_days,
                    safety_stock=safety_stock,
                    reorder_point_value=round(reorder_point, 2),
                    current_stock=current_stock,
                    reorder_status=(
                        "URGENT_ORDER_NOW" if current_stock <= reorder_point * 0.5
                        else "PLANNED_REORDER" if current_stock <= reorder_point
                        else "SAFE"
                    ),
                    days_until_stockout=(
                        int(current_stock / avg_daily_demand)
                        if avg_daily_demand > 0
                        else None
                    ),
                ))

            # Calculate days to stockout for response
            if avg_daily_demand > 0:
                days_until_stockout = int(
                    current_stock / avg_daily_demand
                )
            else:
                days_until_stockout = None

            # Determine status for response
            if current_stock <= safety_stock:
                status = "Critical"
            elif current_stock <= reorder_point:
                status = "Low"
            else:
                status = "Optimal"

            results.append({
                "sku": inventory.sku,
                "product_name": (
                    sku_record.description
                    or inventory.sku
                ),
                "warehouse": inventory.warehouse,
                "current": current_stock,
                "reorder_point": round(
                    reorder_point,
                    2,
                ),
                "safety_stock": round(
                    safety_stock,
                    2,
                ),
                "days_to_stockout": days_until_stockout,
                "status": status,
            })

        # Commit all persistence changes
        db.commit()

        return {
            "data": results
        }