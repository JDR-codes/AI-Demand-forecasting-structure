#fastapi_app/services/inventory/inventory_data_service.py
"""
Inventory Data Service
----------------------
Provides forecast and historical demand data to Inventory services.

Inventory must never fabricate demand values.
Forward-looking demand comes from ForecastResult.is_forecast=True.
Historical demand comes from ForecastResult.is_forecast=False.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional

from sqlalchemy.orm import Session

from fastapi_app.models.forecast_job_model import (
    ForecastJob,
    ForecastJobStatus,
    ForecastResult,
)


class InventoryDataService:
    """Read-only data access used by Inventory optimization services."""

    @staticmethod
    def _get_latest_completed_forecast_job(
        db: Session,
        sku: str,
        warehouse: Optional[str] = None,
    ) -> Optional[ForecastJob]:
        """
        Get the single latest completed forecast job for a SKU/warehouse.
        This ensures all results come from the same forecast job.
        """
        query = (
            db.query(ForecastJob)
            .filter(
                ForecastJob.status == ForecastJobStatus.COMPLETED,
            )
        )

        # Filter by SKU if there's a relationship
        # Note: This may need adjustment based on your actual relationship
        # If ForecastJob doesn't have SKU directly, you may need to join through ForecastResult
        if sku:
            query = query.join(
                ForecastResult,
                ForecastResult.forecast_job_id == ForecastJob.id,
            ).filter(ForecastResult.sku == sku)

            if warehouse:
                query = query.filter(ForecastResult.warehouse == warehouse)

        return query.order_by(ForecastJob.completed_at.desc()).first()

    @staticmethod
    def get_latest_completed_forecast(
        db: Session,
        sku: str,
        warehouse: Optional[str] = None,
    ) -> List[ForecastResult]:
        """
        Get the latest completed forecast for a SKU/warehouse.
        All results come from the same, single latest forecast job.
        """

        # First, get the latest completed job for this SKU/warehouse
        latest_job = InventoryDataService._get_latest_completed_forecast_job(
            db=db,
            sku=sku,
            warehouse=warehouse,
        )

        if not latest_job:
            return []

        # Then fetch all results for that specific job
        query = (
            db.query(ForecastResult)
            .filter(
                ForecastResult.forecast_job_id == latest_job.id,
                ForecastResult.sku == sku,
                ForecastResult.is_forecast.is_(True),
            )
        )

        if warehouse:
            query = query.filter(ForecastResult.warehouse == warehouse)

        return query.order_by(ForecastResult.forecast_date.asc()).all()

    @staticmethod
    def get_forecast_demand(
        db: Session,
        sku: str,
        warehouse: Optional[str] = None,
        days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Return forecast demand metrics for Inventory.

        Returns:
            average_daily_demand
            total_demand
            peak_daily_demand
            forecast_days
            forecast_results
        """

        results = InventoryDataService.get_latest_completed_forecast(
            db=db,
            sku=sku,
            warehouse=warehouse,
        )

        if days is not None:
            results = results[:days]

        if not results:
            return {
                "available": False,
                "average_daily_demand": 0.0,
                "total_demand": 0.0,
                "peak_daily_demand": 0.0,
                "forecast_days": 0,
                "forecast_results": [],
            }

        predictions = [
            max(float(result.prediction or 0), 0.0)
            for result in results
        ]

        total_demand = sum(predictions)
        average_daily_demand = (
            total_demand / len(predictions)
            if predictions
            else 0.0
        )

        return {
            "available": True,
            "average_daily_demand": average_daily_demand,
            "total_demand": total_demand,
            "peak_daily_demand": max(predictions, default=0.0),
            "forecast_days": len(predictions),
            "forecast_results": results,
        }

    @staticmethod
    def get_historical_demand(
        db: Session,
        sku: str,
        warehouse: Optional[str] = None,
        days: int = 30,
    ) -> Dict[str, Any]:
        """
        Get historical actual demand.

        ForecastResult stores historical values with is_forecast=False.
        Uses the latest completed forecast job for historical data consistency.
        """

        # Get the latest completed job for this SKU/warehouse
        latest_job = InventoryDataService._get_latest_completed_forecast_job(
            db=db,
            sku=sku,
            warehouse=warehouse,
        )

        if not latest_job:
            return {
                "available": False,
                "average_daily_demand": 0.0,
                "total_demand": 0.0,
                "historical_days": 0,
                "historical_results": [],
            }

        # Fetch historical results from the same job
        query = (
            db.query(ForecastResult)
            .filter(
                ForecastResult.forecast_job_id == latest_job.id,
                ForecastResult.sku == sku,
                ForecastResult.is_forecast.is_(False),
            )
        )

        if warehouse:
            query = query.filter(ForecastResult.warehouse == warehouse)

        results = (
            query
            .order_by(ForecastResult.forecast_date.desc())
            .limit(days)
            .all()
        )

        # Return chronological order.
        results.reverse()

        actuals = [
            max(
                float(
                    result.actual_value
                    if result.actual_value is not None
                    else result.prediction or 0
                ),
                0.0,
            )
            for result in results
        ]

        total_demand = sum(actuals)

        return {
            "available": bool(actuals),
            "average_daily_demand": (
                total_demand / len(actuals)
                if actuals
                else 0.0
            ),
            "total_demand": total_demand,
            "historical_days": len(actuals),
            "historical_results": results,
        }