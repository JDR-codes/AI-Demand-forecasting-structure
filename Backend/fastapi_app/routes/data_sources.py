# fastapi_app/routes/data_sources.py
from fastapi import APIRouter, HTTPException, Depends, Query, BackgroundTasks
from typing import List, Optional
from sqlalchemy.orm import Session
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import logging

from fastapi_app.core.dependencies import get_current_user, require_permission_dep
from fastapi_app.db.session import get_db
from fastapi_app.services.data_integration.data_source_service import (
    get_all_data_sources,
    create_data_source,
    get_data_source,
    update_data_source,
    delete_data_source,
    sync_data_source,
    schedule_sync_data_source,
    get_data_source_health,
    get_data_source_dashboard_metrics,
    get_data_source_logs,
)
from fastapi_app.services.data_integration.database_setup_service import DatabaseSetupService
from fastapi_app.schemas.data_source_schema import (
    DataSourceCreate,
    DataSourceUpdate,
    DataSourceOut,
    DataSourceLookup,
    SyncScheduleCreate,
    SyncScheduleUpdate,
    SyncScheduleOut,
    DataSourceDashboardMetrics,
    DataSourceType,
    DataSourceProvider,
)
from fastapi_app.schemas.database_setup_schema import (
    DatabaseProvider,
    DatabaseConnectionDetails,
    ConnectionTestRequest,
    ConnectionTestResponse,
    SelectTablesRequest,
    FieldMappingRequest,
    FinalizeDatabaseSourceRequest,
    DatabaseSourceSetupResponse,
)
from fastapi_app.services.scheduler.scheduler_service import scheduler
from fastapi_app.models.auth_model import User
from fastapi_app.services.data_integration.sync_job_service import SyncJobService
from fastapi_app.services.background.task_manager import TaskManager
from fastapi_app.services.data_integration.test_connection_service import TestConnectionService
from fastapi_app.models.data_source_model import DataSource, DataSourceSetupStep
from fastapi_app.models.sync_schedule_model import SyncSchedule

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/data-sources", tags=["Data Sources"])

# ============================================================================
# DASHBOARD
# ============================================================================

@router.get("/dashboard", response_model=DataSourceDashboardMetrics)
def get_data_source_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get dashboard metrics for data sources."""
    return get_data_source_dashboard_metrics(db)


# ============================================================================
# DATABASE SETUP - STEP 1: Get Available Providers
# ============================================================================

@router.get("/database/providers")
def get_database_providers(
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get available database providers for setup."""
    return DatabaseSetupService.get_providers()


@router.get("/database/providers/{provider}")
def get_database_provider_config(
    provider: DatabaseProvider,
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get configuration for a specific database provider."""
    config = DatabaseSetupService.get_provider_config(provider)
    if not config:
        raise HTTPException(status_code=404, detail="Provider not found")
    return config


# ============================================================================
# DATABASE SETUP - STEP 2: Create Data Source with Connection Details
# ============================================================================

@router.post("/", response_model=DataSourceOut)
def create_data_source_endpoint(
    payload: DataSourceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Create a new data source."""
    data = payload.dict()
    data["created_by"] = current_user.id
    
    # If it's a database source, set initial setup step
    if data.get("type") == DataSourceType.DATABASE.value:
        data["setup_step"] = DataSourceSetupStep.CONNECTION_DETAILS.value
        data["setup_completed"] = False
    
    ds = create_data_source(db, data)
    
    # Auto-test connection for database sources
    if ds.type == DataSourceType.DATABASE and ds.provider:
        try:
            # Map provider
            provider_map = {
                "MYSQL": DatabaseProvider.MYSQL,
                "POSTGRES": DatabaseProvider.POSTGRES,
                "SQL_SERVER": DatabaseProvider.SQL_SERVER,
                "ORACLE": DatabaseProvider.ORACLE,
                "MONGODB": DatabaseProvider.MONGODB,
                "SQLITE": DatabaseProvider.SQLITE,
            }
            provider = provider_map.get(ds.provider.value if ds.provider else "")
            if provider:
                result = DatabaseSetupService.test_connection(
                    provider,
                    ds.host or "",
                    ds.port or 0,
                    ds.database_name or "",
                    ds.username or "",
                    ds.password or "",
                )
                if result.get("success"):
                    ds.status = "idle"
                    ds.health = "healthy"
                else:
                    ds.status = "error"
                    ds.health = "error"
                    ds.last_error = result.get("message")
                db.commit()
        except Exception as e:
            logger.warning(f"Initial connection test failed: {e}")
    
    return ds


# ============================================================================
# DATABASE SETUP - STEP 3: Test Connection
# ============================================================================

@router.post("/test-connection", response_model=ConnectionTestResponse)
def test_database_connection(
    request: ConnectionTestRequest,
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Test connection to a database."""
    result = DatabaseSetupService.test_connection(
        request.provider,
        request.host,
        request.port,
        request.database_name,
        request.username,
        request.password,
    )
    return ConnectionTestResponse(**result)


@router.post("/{data_source_id}/test-connection")
def test_existing_connection(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Test connection for an existing data source."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")

    # For database sources, use specialized test
    if ds.type == DataSourceType.DATABASE and ds.provider:
        provider_map = {
            "MYSQL": DatabaseProvider.MYSQL,
            "POSTGRES": DatabaseProvider.POSTGRES,
            "SQL_SERVER": DatabaseProvider.SQL_SERVER,
            "ORACLE": DatabaseProvider.ORACLE,
            "MONGODB": DatabaseProvider.MONGODB,
            "SQLITE": DatabaseProvider.SQLITE,
        }
        provider = provider_map.get(ds.provider.value if ds.provider else "")
        if provider:
            result = DatabaseSetupService.test_connection(
                provider,
                ds.host or "",
                ds.port or 0,
                ds.database_name or "",
                ds.username or "",
                ds.password or "",
            )
            # Update status
            if result.get("success"):
                ds.status = "idle"
                ds.health = "healthy"
            else:
                ds.status = "error"
                ds.health = "error"
                ds.last_error = result.get("message")
            db.commit()
            return result  # Return dict directly, not ConnectionTestResponse
    
    # For other source types, use generic test
    result = TestConnectionService.test_connection_with_history(db, ds)
    return result


# ============================================================================
# DATABASE SETUP - STEP 4: Get Tables
# ============================================================================

@router.get("/{data_source_id}/tables")
def get_data_source_tables(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get list of tables from a database data source."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    tables = DatabaseSetupService.get_tables(db, data_source_id)
    return {
        "datasource_id": data_source_id,
        "tables": tables,
        "total_tables": len(tables),
    }


@router.get("/{data_source_id}/tables/{table_name}/preview")
def get_table_preview(
    data_source_id: int,
    table_name: str,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get preview of table data."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    preview = DatabaseSetupService.get_table_preview(db, data_source_id, table_name, limit)
    if "error" in preview:
        raise HTTPException(status_code=400, detail=preview["error"])
    
    return preview


@router.post("/{data_source_id}/tables/select")
def select_tables(
    data_source_id: int,
    request: SelectTablesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Select tables for a database data source."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    ds.selected_tables = request.selected_tables
    ds.data_category = request.data_category.value
    ds.setup_step = DataSourceSetupStep.COLUMN_MAPPING.value
    
    db.commit()
    db.refresh(ds)
    
    return {
        "message": f"Selected {len(request.selected_tables)} tables",
        "datasource_id": data_source_id,
        "tables": request.selected_tables,
        "data_category": request.data_category.value,
        "next_step": "Configure column mappings"
    }


# ============================================================================
# DATABASE SETUP - STEP 5: Column Mapping
# ============================================================================

@router.get("/database/field-templates")
def get_field_mapping_templates(
    data_category: Optional[str] = Query(None),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get field mapping templates for different data categories."""
    templates = DatabaseSetupService.get_all_field_templates()
    
    if data_category:
        template = templates.get(data_category)
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        return template
    
    return templates


@router.get("/{data_source_id}/tables/{table_name}/field-mapping")
def get_field_mapping(
    data_source_id: int,
    table_name: str,
    data_category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get field mapping preview for a table."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    category = data_category or ds.data_category
    
    result = DatabaseSetupService.get_field_mapping_preview(
        db, data_source_id, table_name, category
    )
    
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    
    return result


@router.post("/{data_source_id}/field-mapping")
def save_field_mappings(
    data_source_id: int,
    request: FieldMappingRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Save field mappings for a table."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    result = DatabaseSetupService.save_field_mappings(
        db,
        data_source_id,
        request.table_name,
        request.mappings,
        request.data_category.value,
        request.save_as_template,
        request.template_name
    )
    
    if not result:
        raise HTTPException(status_code=500, detail="Failed to save mappings")
    
    return {
        "message": "Field mappings saved successfully",
        "datasource_id": data_source_id,
        "table_name": request.table_name,
        "mappings_count": len(request.mappings),
        "data_category": request.data_category.value,
        "save_as_template": request.save_as_template,
        "template_name": request.template_name,
        "next_step": "Finalize setup"
    }


@router.post("/{data_source_id}/apply-template/{template_id}")
def apply_mapping_template(
    data_source_id: int,
    template_id: str,
    table_name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Apply a field mapping template to a table."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    # Template ID format: template_{data_category}
    if not template_id.startswith("template_"):
        raise HTTPException(status_code=400, detail="Invalid template ID")
    
    data_category = template_id.replace("template_", "")
    
    # Get table columns
    tables = DatabaseSetupService.get_tables(db, data_source_id)
    table_columns = None
    for table in tables:
        if table["name"] == table_name:
            table_columns = table["columns"]
            break
    
    if not table_columns:
        raise HTTPException(status_code=404, detail="Table not found")
    
    # Auto-map fields
    mappings = DatabaseSetupService.auto_map_fields(table_columns, data_category)
    
    # Save mappings
    result = DatabaseSetupService.save_field_mappings(
        db,
        data_source_id,
        table_name,
        mappings,
        data_category,
        save_as_template=False
    )
    
    if not result:
        raise HTTPException(status_code=500, detail="Failed to apply template")
    
    matched_count = sum(1 for m in mappings if m.source_column)
    
    return {
        "message": "Template applied successfully",
        "datasource_id": data_source_id,
        "table_name": table_name,
        "data_category": data_category,
        "mappings": [m.dict() for m in mappings],
        "matched_count": matched_count,
        "total_fields": len(mappings),
        "completion_percentage": (matched_count / len(mappings) * 100) if mappings else 0
    }


# ============================================================================
# DATABASE SETUP - STEP 6: Finalize Setup
# ============================================================================

@router.post("/{data_source_id}/finalize-database")
def finalize_database_setup(
    data_source_id: int,
    request: FinalizeDatabaseSourceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Finalize database source setup."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    if ds.type != DataSourceType.DATABASE:
        raise HTTPException(status_code=400, detail="Not a database source")
    
    # Convert mappings
    table_mappings = {}
    for table_name, mappings in request.table_mappings.items():
        table_mappings[table_name] = mappings
    
    result = DatabaseSetupService.finalize_setup(
        db,
        data_source_id,
        request.name,
        request.sync_frequency,
        request.data_category.value,
        table_mappings
    )
    
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    
    # Schedule sync if not manual
    if request.sync_frequency and request.sync_frequency != "manual":
        try:
            scheduler.schedule_sync(ds.id, request.sync_frequency)
        except Exception as e:
            logger.warning(f"Failed to schedule sync: {e}")
    
    return {
        "message": "Database source setup completed successfully",
        "data_source_id": ds.id,
        "name": ds.name,
        "provider": ds.provider.value if ds.provider else "",
        "selected_tables": ds.selected_tables or [],
        "data_category": request.data_category.value,
        "mappings_completed": len(request.table_mappings),
        "next_steps": [
            "View data source in the list",
            "Set up automated sync schedule",
            "Monitor data ingestion",
            "View imported data in raw tables"
        ]
    }


# ============================================================================
# DATABASE SETUP - Get Setup Status
# ============================================================================

@router.get("/{data_source_id}/setup-status")
def get_setup_status(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get the current setup status of a data source."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    
    # For non-database sources, return simple status
    if ds.type != DataSourceType.DATABASE:
        return {
            "datasource_id": data_source_id,
            "type": ds.type.value,
            "is_completed": ds.setup_completed,
            "is_enabled": ds.is_enabled,
            "status": ds.status,
        }
    
    status_map = {
        DataSourceSetupStep.SELECT_TYPE.value: {"step": 0, "label": "Select Database Type", "completed": False},
        DataSourceSetupStep.CONNECTION_DETAILS.value: {"step": 1, "label": "Enter Connection Details", "completed": False},
        DataSourceSetupStep.TEST_CONNECTION.value: {"step": 2, "label": "Test Connection", "completed": False},
        DataSourceSetupStep.SELECT_TABLES.value: {"step": 3, "label": "Select Tables", "completed": False},
        DataSourceSetupStep.COLUMN_MAPPING.value: {"step": 4, "label": "Configure Column Mapping", "completed": False},
        DataSourceSetupStep.FINALIZE.value: {"step": 5, "label": "Finalize Setup", "completed": False},
        DataSourceSetupStep.COMPLETED.value: {"step": 6, "label": "Setup Complete", "completed": True},
    }
    
    current_step = ds.setup_step or DataSourceSetupStep.SELECT_TYPE.value
    status = status_map.get(current_step, status_map[DataSourceSetupStep.SELECT_TYPE.value])
    
    return {
        "datasource_id": data_source_id,
        "type": ds.type.value,
        "current_step": current_step,
        "step_label": status["label"],
        "step_number": status["step"],
        "is_completed": ds.setup_completed or current_step == DataSourceSetupStep.COMPLETED.value,
        "has_selected_tables": bool(ds.selected_tables),
        "has_column_mappings": bool(ds.column_mappings),
        "total_steps": 6,
        "is_enabled": ds.is_enabled,
        "status": ds.status,
    }


# ============================================================================
# SCHEDULE OPERATIONS
# ============================================================================

@router.post("/schedules", response_model=SyncScheduleOut)
def create_schedule_endpoint(
    payload: SyncScheduleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Create a new sync schedule."""
    # Validate timezone
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid timezone: {payload.timezone}"
        )

    # Validate data sources for specific scope
    if payload.scope == "specific":
        if not payload.data_source_ids:
            raise HTTPException(
                status_code=400,
                detail="At least one data source is required for 'specific' scope"
            )

        sources = (
            db.query(DataSource)
            .filter(
                DataSource.id.in_(payload.data_source_ids),
                DataSource.is_enabled.is_(True)
            )
            .all()
        )

        if len(sources) != len(set(payload.data_source_ids)):
            raise HTTPException(
                status_code=400,
                detail="One or more selected data sources are unavailable or disabled"
            )

    # Create schedule in database
    schedule = SyncSchedule(
        scope=payload.scope,
        schedule_type=payload.schedule_type,
        frequency=payload.frequency,
        run_method=payload.run_method,
        timezone=payload.timezone,
        data_source_ids=payload.data_source_ids,
        custom_runs=[r.model_dump(mode="json") for r in payload.custom_runs] if payload.custom_runs else None,
        run_times=[r.isoformat() for r in payload.run_times] if payload.run_times else None,
        weekdays=payload.weekdays,
        interval_value=payload.interval_value,
        interval_unit=payload.interval_unit,
        window_start_time=payload.window_start_time,
        window_end_time=payload.window_end_time,
        start_date=payload.start_date,
        end_date=payload.end_date,
        monthly_runs=[r.model_dump(mode="json") for r in payload.monthly_runs] if payload.monthly_runs else None,
        is_active=True,
        created_by=current_user.id
    )

    db.add(schedule)
    db.commit()
    db.refresh(schedule)

    # Register with APScheduler
    try:
        scheduler.schedule_sync_from_db(db, schedule.id)
    except Exception as e:
        # If scheduling fails, deactivate the schedule
        schedule.is_active = False
        db.commit()
        raise HTTPException(
            status_code=500,
            detail=f"Failed to schedule: {str(e)}"
        )

    return schedule


@router.get("/schedules", response_model=List[SyncScheduleOut])
def list_schedules_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """List all sync schedules."""
    schedules = db.query(SyncSchedule).order_by(SyncSchedule.created_at.desc()).all()
    return schedules


@router.get("/schedules/{schedule_id}", response_model=SyncScheduleOut)
def get_schedule_endpoint(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get a specific sync schedule."""
    schedule = db.query(SyncSchedule).filter(SyncSchedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return schedule


@router.put("/schedules/{schedule_id}", response_model=SyncScheduleOut)
def update_schedule_endpoint(
    schedule_id: int,
    payload: SyncScheduleUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Update a sync schedule."""
    schedule = db.query(SyncSchedule).filter(SyncSchedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Validate timezone
    try:
        ZoneInfo(payload.timezone)
    except ZoneInfoNotFoundError:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid timezone: {payload.timezone}"
        )

    # Validate data sources for specific scope
    if payload.scope == "specific":
        if not payload.data_source_ids:
            raise HTTPException(
                status_code=400,
                detail="At least one data source is required for 'specific' scope"
            )

        unique_ids = list(set(payload.data_source_ids))
        sources = (
            db.query(DataSource)
            .filter(
                DataSource.id.in_(unique_ids),
                DataSource.is_enabled.is_(True)
            )
            .all()
        )

        if len(sources) != len(unique_ids):
            raise HTTPException(
                status_code=400,
                detail="One or more selected data sources are unavailable or disabled"
            )

    # Update schedule
    schedule.scope = payload.scope
    schedule.schedule_type = payload.schedule_type
    schedule.frequency = payload.frequency
    schedule.run_method = payload.run_method
    schedule.timezone = payload.timezone
    schedule.data_source_ids = payload.data_source_ids
    schedule.custom_runs = [r.model_dump(mode="json") for r in payload.custom_runs] if payload.custom_runs else None
    schedule.run_times = [r.isoformat() for r in payload.run_times] if payload.run_times else None
    schedule.weekdays = payload.weekdays
    schedule.interval_value = payload.interval_value
    schedule.interval_unit = payload.interval_unit
    schedule.window_start_time = payload.window_start_time
    schedule.window_end_time = payload.window_end_time
    schedule.start_date = payload.start_date
    schedule.end_date = payload.end_date
    schedule.monthly_runs = [r.model_dump(mode="json") for r in payload.monthly_runs] if payload.monthly_runs else None
    schedule.updated_at = datetime.utcnow()

    db.commit()
    db.refresh(schedule)

    # Re-register with APScheduler
    scheduler.remove_schedule_jobs(schedule_id)
    if schedule.is_active:
        try:
            scheduler.schedule_sync_from_db(db, schedule.id)
        except Exception as e:
            schedule.is_active = False
            db.commit()
            raise HTTPException(
                status_code=500,
                detail=f"Failed to reschedule: {str(e)}"
            )

    return schedule


@router.delete("/schedules/{schedule_id}")
def delete_schedule_endpoint(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Delete a sync schedule."""
    schedule = db.query(SyncSchedule).filter(SyncSchedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Remove from APScheduler
    scheduler.remove_schedule_jobs(schedule_id)

    db.delete(schedule)
    db.commit()

    return {"deleted": True, "schedule_id": schedule_id}


@router.post("/schedules/{schedule_id}/toggle")
def toggle_schedule_endpoint(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Toggle a schedule's active status."""
    schedule = db.query(SyncSchedule).filter(SyncSchedule.id == schedule_id).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    schedule.is_active = not schedule.is_active
    schedule.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(schedule)

    if schedule.is_active:
        scheduler.schedule_sync_from_db(db, schedule.id)
        message = "Schedule activated"
    else:
        scheduler.remove_schedule_jobs(schedule_id)
        message = "Schedule deactivated"

    return {"message": message, "is_active": schedule.is_active}


# ============================================================================
# CRUD OPERATIONS
# ============================================================================

@router.get("/", response_model=List[DataSourceOut])
def list_data_sources(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    return get_all_data_sources(db)


@router.get("/lookup", response_model=List[DataSourceLookup])
def lookup_data_sources(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Retrieve lightweight public metadata for data source picker dropdowns."""
    return get_all_data_sources(db)


@router.get("/{data_source_id}", response_model=DataSourceOut)
def get_data_source_endpoint(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    return ds


@router.put("/{data_source_id}", response_model=DataSourceOut)
def update_data_source_endpoint(
    data_source_id: int,
    payload: DataSourceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    ds = update_data_source(db, data_source_id, payload.dict())
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")
    return ds


@router.delete("/{data_source_id}")
def delete_data_source_endpoint(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:delete")),
):
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")

    # Clean up schedules referencing this data source
    schedules = db.query(SyncSchedule).filter(SyncSchedule.scope == "specific").all()
    for schedule in schedules:
        ids = schedule.data_source_ids or []
        if data_source_id in ids or str(data_source_id) in ids:
            # Remove the ID
            new_ids = [x for x in ids if x != data_source_id and str(x) != str(data_source_id)]
            
            # Remove existing scheduler jobs first
            scheduler.remove_schedule_jobs(schedule.id)
            
            if not new_ids:
                # Deactivate the schedule if no sources remain
                schedule.is_active = False
                schedule.data_source_ids = []
                db.commit()
            else:
                # Update data source IDs and reschedule
                schedule.data_source_ids = new_ids
                db.commit()
                if schedule.is_active:
                    scheduler.schedule_sync_from_db(db, schedule.id)

    if not delete_data_source(db, data_source_id):
        raise HTTPException(status_code=404, detail="Data source not found")
        
    scheduler.remove_sync(data_source_id)
    return {"deleted": True}


# ============================================================================
# SYNC OPERATIONS
# ============================================================================

@router.post("/{data_source_id}/sync")
def sync_data_source_endpoint(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Sync a data source."""
    ds = get_data_source(db, data_source_id)
    if not ds:
        raise HTTPException(status_code=404, detail="Data source not found")

    # Create sync job
    job = SyncJobService.create_job(db, data_source_id, triggered_by="manual")

    # Run in background
    TaskManager.run_sync_job(job.job_id)

    return {
        "message": "Sync job started",
        "job_id": job.job_id,
        "status": job.status.value
    }


@router.post("/sync-all")
def sync_all_data_sources_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:write")),
):
    """Sync all enabled data sources."""
    sources = (
        db.query(DataSource)
        .filter(DataSource.is_enabled.is_(True))
        .all()
    )

    if not sources:
        return {
            "message": "No enabled data sources found",
            "sources": 0,
            "job_ids": []
        }

    job_ids = []

    for ds in sources:
        job = SyncJobService.create_job(db, ds.id, triggered_by="manual")
        TaskManager.run_sync_job(job.job_id)
        job_ids.append(job.job_id)

    return {
        "message": f"Started sync for {len(sources)} data sources",
        "sources": len(sources),
        "job_ids": job_ids
    }


# ============================================================================
# HEALTH & LOGS
# ============================================================================

@router.get("/{data_source_id}/health")
def data_source_health_endpoint(
    data_source_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    health = get_data_source_health(db, data_source_id)
    if not health:
        raise HTTPException(status_code=404, detail="Data source not found")
    return health


@router.get("/{data_source_id}/logs")
def data_source_logs_endpoint(
    data_source_id: int,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission_dep("data_sources:read")),
):
    """Get logs for a data source."""
    logs = get_data_source_logs(db, data_source_id, limit)
    return {"logs": logs, "count": len(logs)}