# fastapi_app/services/inventory/warehouse_analytics_service.py
"""
Warehouse Analytics Service
---------------------------
Warehouse-level inventory distribution and summary metrics.
"""

from typing import List, Dict, Any

from sqlalchemy.orm import Session
from sqlalchemy import func

from fastapi_app.models.inventory_model import (
    WarehouseInventory,
    InventorySKU,
)


class WarehouseAnalyticsService:
    """Provide warehouse analytics."""

    @staticmethod
    def get_warehouse_distribution(
        db: Session,
    ) -> List[Dict[str, Any]]:

        rows = (
            db.query(
                WarehouseInventory.warehouse,
                func.sum(
                    WarehouseInventory.current_stock
                ).label("total_units"),
            )
            .group_by(
                WarehouseInventory.warehouse
            )
            .all()
        )

        total = sum(
            float(row.total_units or 0)
            for row in rows
        )

        return [
            {
                "warehouse": row.warehouse,
                "total_units":
                    float(row.total_units or 0),
                "percentage": round(
                    (
                        float(row.total_units or 0)
                        / total
                        * 100
                    )
                    if total > 0
                    else 0,
                    2,
                ),
            }
            for row in rows
        ]

    @staticmethod
    def get_value_distribution(
        db: Session,
    ) -> List[Dict[str, Any]]:

        rows = (
            db.query(
                WarehouseInventory.warehouse,
                func.sum(
                    WarehouseInventory.current_stock
                    * InventorySKU.unit_cost
                ).label("total_value"),
            )
            .join(
                InventorySKU,
                WarehouseInventory.sku
                == InventorySKU.sku,
            )
            .group_by(
                WarehouseInventory.warehouse
            )
            .all()
        )

        total = sum(
            float(row.total_value or 0)
            for row in rows
        )

        return [
            {
                "warehouse": row.warehouse,
                "inventory_value":
                    float(row.total_value or 0),
                "percentage": round(
                    (
                        float(row.total_value or 0)
                        / total
                        * 100
                    )
                    if total > 0
                    else 0,
                    2,
                ),
            }
            for row in rows
        ]

    @staticmethod
    def get_warehouse_summary(
        db: Session,
    ) -> List[Dict[str, Any]]:

        rows = (
            db.query(
                WarehouseInventory.warehouse,
                WarehouseInventory.region,
                func.sum(
                    WarehouseInventory.current_stock
                ).label("total_units"),
                func.sum(
                    WarehouseInventory.current_stock
                    * InventorySKU.unit_cost
                ).label("inventory_value"),
                func.count(
                    func.distinct(
                        InventorySKU.category
                    )
                ).label("item_types"),
            )
            .join(
                InventorySKU,
                WarehouseInventory.sku
                == InventorySKU.sku,
            )
            .group_by(
                WarehouseInventory.warehouse,
                WarehouseInventory.region,
            )
            .all()
        )

        return [
            {
                "warehouse": row.warehouse,
                "region": row.region,
                "total_units": round(
                    float(row.total_units or 0),
                    2,
                ),
                "inventory_value": round(
                    float(row.inventory_value or 0),
                    2,
                ),
                "item_types":
                    int(row.item_types or 0),
            }
            for row in rows
        ]