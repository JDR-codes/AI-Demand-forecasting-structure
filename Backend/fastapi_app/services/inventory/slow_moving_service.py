# fastapi_app/services/inventory/slow_moving_service.py
"""
Slow Moving Inventory Service
-----------------------------
Identifies slow-moving inventory using historical actual demand.
"""

from typing import List, Dict, Any
from datetime import datetime

from sqlalchemy.orm import Session

from fastapi_app.models.inventory_model import (
    WarehouseInventory,
    InventorySKU,
    SlowMovingInventory,
)

from fastapi_app.services.inventory.inventory_data_service import (
    InventoryDataService,
)


class SlowMovingService:
    """Analyze historical inventory movement."""

    @staticmethod
    def get_slow_moving_items(
        db: Session,
    ) -> List[Dict[str, Any]]:

        all_inventory = (
            db.query(WarehouseInventory)
            .join(
                InventorySKU,
                WarehouseInventory.sku == InventorySKU.sku,
            )
            .all()
        )

        results = []

        for inventory in all_inventory:

            sku_record = inventory.inventory_sku

            historical = (
                InventoryDataService.get_historical_demand(
                    db=db,
                    sku=inventory.sku,
                    warehouse=inventory.warehouse,
                    days=30,
                )
            )

            current_stock = float(
                inventory.current_stock or 0
            )

            if historical["available"]:
                avg_daily_sales = historical[
                    "average_daily_demand"
                ]
            else:
                avg_daily_sales = 0.0

            if avg_daily_sales > 0:
                days_in_stock = (
                    current_stock / avg_daily_sales
                )

                turnover_ratio = (
                    365 / days_in_stock
                    if days_in_stock > 0
                    else 0
                )
            else:
                # No historical movement means we cannot
                # demonstrate turnover.
                days_in_stock = None
                turnover_ratio = 0.0

            if days_in_stock is None:
                level = "critical"

            elif days_in_stock > 180:
                level = "critical"

            elif days_in_stock > 120:
                level = "high"

            elif days_in_stock > 60:
                level = "medium"

            else:
                level = "low"

            product_name = (
                sku_record.description
                if sku_record
                else inventory.sku
            )

            result = {
                "sku": inventory.sku,
                "product_name": product_name,
                "warehouse": inventory.warehouse,
                "current_stock": current_stock,
                "turnover_ratio": round(
                    turnover_ratio,
                    2,
                ),
                "days_in_stock": (
                    round(days_in_stock, 2)
                    if days_in_stock is not None
                    else None
                ),
                "slow_moving_level": level,
            }

            results.append(result)

            # Persist current analytical snapshot.
            existing = (
                db.query(SlowMovingInventory)
                .filter_by(
                    sku=inventory.sku,
                    warehouse=inventory.warehouse,
                )
                .first()
            )

            if existing:

                existing.current_stock = current_stock
                existing.days_in_stock = days_in_stock
                existing.turnover_ratio = turnover_ratio
                existing.slow_moving_level = level
                existing.updated_at = datetime.utcnow()

            else:

                db.add(
                    SlowMovingInventory(
                        sku=inventory.sku,
                        warehouse=inventory.warehouse,
                        region=inventory.region,
                        current_stock=current_stock,
                        days_in_stock=days_in_stock,
                        turnover_ratio=turnover_ratio,
                        slow_moving_level=level,
                    )
                )

        db.commit()

        return results