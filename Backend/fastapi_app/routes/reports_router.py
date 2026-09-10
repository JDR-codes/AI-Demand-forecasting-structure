from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response
from typing import List, Optional
from sqlalchemy.orm import Session

from fastapi_app.core.dependencies import get_current_user, require_permission_dep
from fastapi_app.db.session import get_db
from fastapi_app.models.auth_model import User
from fastapi_app.schemas.report_schema import (
    ReportGenerateRequest,
    ReportListResponse,
    ReportResponse,
    SKUPerformanceResponse,
    SKUDetailsResponse,
    OverviewResponse,
)
from fastapi_app.services.report.report_service import ReportService

router = APIRouter(prefix="/api/reports", tags=["Reports"])


@router.get("", response_model=List[ReportListResponse])
def list_reports(
    search: Optional[str] = None,
    category: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports

    Return all previously generated reports (newest first), optionally filtered by search query or category/type.
    """
    return ReportService.list_reports(db, search=search, category=category, skip=skip, limit=limit)


@router.get("/overview", response_model=OverviewResponse)
def get_reports_overview(
    region: Optional[str] = None,
    category: Optional[str] = None,
    date_range: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports/overview?region=West&category=Electronics&date_range=12_months

    Full data payload for the Figma Reports Overview landing page:
    - 4 Core KPI cards (Total Revenue Impact, Average Accuracy, Stockouts Prevented, Overstock Reduced)
    - 12-Month Demand vs Forecast chart data
    - 12-Month Forecast Accuracy Trend curve
    - Monthly Business Impact Summary table
    """
    return ReportService.get_overview(
        db, region=region, category=category, date_range=date_range
    )



@router.post("/generate", response_model=ReportResponse)
def generate_report(
    payload: ReportGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:generate")),
):
    """
    POST /api/reports/generate

    The 8 Figma report_type templates:
    1. `executive_summary` — High-level KPI summary, demand drivers, and risk factors
    2. `demand_summary` — Demand trends, actual vs predicted demand
    3. `forecast_summary` — All forecasts (filter by sku / warehouse / region / date range)
    4. `model_performance` — Accuracy and statistical metrics per forecasting model
    5. `inventory_health` — Warehouse stock, urgent reorders, excess stock, carrying costs
    6. `stockout_risk` — At-risk SKUs and days until stockout
    7. `simulation_report` — Scenario comparison and simulated parameters
    8. `custom_report` — Parameterized custom sections (pass `parameters.sections`)

    format: `pdf` (default) | `excel` | `csv` (also `json`)
    """
    try:
        report = ReportService.generate_report(db, payload, user_id=current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return report


@router.get("/sku-performance", response_model=List[SKUPerformanceResponse])
def get_sku_performance(
    search: Optional[str] = None,
    category: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports/sku-performance

    Get SKU performance statistics for SKU reports grid tab with search, category filter, and pagination.
    """
    return ReportService.get_sku_performance(db, search=search, category=category, skip=skip, limit=limit)


@router.get("/sku-details/{sku}", response_model=SKUDetailsResponse)
def get_sku_details(
    sku: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports/sku-details/{sku}

    Get detailed analysis of a single SKU dynamically from database records.
    """
    res = ReportService.get_sku_details(db, sku)
    if not res:
        raise HTTPException(status_code=404, detail=f"SKU '{sku}' details not found")
    return res


@router.get("/{report_id}", response_model=ReportResponse)
def get_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports/{report_id}

    Retrieve a specific report by id including its full data payload.
    """
    report = ReportService.get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@router.delete("/{report_id}")
def delete_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:generate")),
):
    """
    DELETE /api/reports/{report_id}

    Delete a generated report by ID from history.
    """
    success = ReportService.delete_report(db, report_id)
    if not success:
        raise HTTPException(status_code=404, detail="Report not found")
    return {"message": f"Report {report_id} deleted successfully."}


@router.get("/{report_id}/download")
def download_report(
    report_id: int,
    format: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("reports:read")),
):
    """
    GET /api/reports/{report_id}/download

    Download the report as a file attachment. Supports format overrides (pdf, excel, csv, json).
    """
    report = ReportService.get_report(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    try:
        content, media_type, filename = ReportService.get_download_content(report, format_override=format)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )