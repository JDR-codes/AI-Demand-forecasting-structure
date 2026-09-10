# fastapi_app/services/data_integration/database_setup_service.py
"""
Database Setup Service - Specifically for Database data source setup workflow.
This does not affect API, Cloud Storage, or Local Folder sources.
"""
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import create_engine, inspect, text
import logging
from datetime import datetime

from fastapi_app.models.data_source_model import (
    DataSource, 
    DataSourceType, 
    DataSourceProvider,
    DataSourceSetupStep
)
from fastapi_app.schemas.database_setup_schema import (
    DatabaseProvider,
    FieldMapping,
    DataCategory,
    ConnectionTestRequest,
    ConnectionTestResponse,
)
from fastapi_app.services.data_integration.test_connection_service import TestConnectionService

logger = logging.getLogger(__name__)


class DatabaseSetupService:
    """
    Service specifically for Database data source setup.
    Only handles DATABASE type sources.
    """
    
    # Provider configurations
    PROVIDER_CONFIGS = {
        DatabaseProvider.MYSQL: {
            "label": "MySQL",
            "default_port": 3306,
            "driver": "mysql+pymysql",
            "connection_template": "mysql+pymysql://{username}:{password}@{host}:{port}/{database_name}",
            "icon": "mysql",
        },
        DatabaseProvider.POSTGRES: {
            "label": "PostgreSQL",
            "default_port": 5432,
            "driver": "postgresql+psycopg2",
            "connection_template": "postgresql+psycopg2://{username}:{password}@{host}:{port}/{database_name}",
            "icon": "postgresql",
        },
        DatabaseProvider.SQL_SERVER: {
            "label": "SQL Server",
            "default_port": 1433,
            "driver": "mssql+pymssql",
            "connection_template": "mssql+pymssql://{username}:{password}@{host}:{port}/{database_name}",
            "icon": "sqlserver",
        },
        DatabaseProvider.ORACLE: {
            "label": "Oracle",
            "default_port": 1521,
            "driver": "oracle",
            "connection_template": "oracle://{username}:{password}@{host}:{port}/{database_name}",
            "icon": "oracle",
        },
        DatabaseProvider.MONGODB: {
            "label": "MongoDB",
            "default_port": 27017,
            "driver": "mongodb",
            "connection_template": "mongodb://{username}:{password}@{host}:{port}/{database_name}",
            "icon": "mongodb",
        },
        DatabaseProvider.SQLITE: {
            "label": "SQLite",
            "default_port": None,
            "driver": "sqlite",
            "connection_template": "sqlite:///{database_name}",
            "icon": "sqlite",
        },
    }
    
    # Field mapping templates for different data categories
    FIELD_TEMPLATES = {
        DataCategory.SALES.value: {
            "name": "Sales Data Mapping",
            "description": "Standard mapping for sales transaction data",
            "fields": [
                {"target_field": "sku", "target_label": "SKU ID", "target_type": "text", "is_required": True},
                {"target_field": "date", "target_label": "Sales Date", "target_type": "date", "is_required": True},
                {"target_field": "warehouse", "target_label": "Warehouse ID", "target_type": "text", "is_required": False},
                {"target_field": "region", "target_label": "Region", "target_type": "text", "is_required": False},
                {"target_field": "country", "target_label": "Country Set", "target_type": "text", "is_required": False},
                {"target_field": "order_id", "target_label": "Order ID", "target_type": "text", "is_required": False},
                {"target_field": "unit_price", "target_label": "Unit Price", "target_type": "number", "is_required": False},
                {"target_field": "order_total", "target_label": "Order Total", "target_type": "number", "is_required": True},
                {"target_field": "demand", "target_label": "Demand Quantity", "target_type": "number", "is_required": False},
                {"target_field": "units", "target_label": "Units Sold", "target_type": "number", "is_required": False},
            ]
        },
        DataCategory.INVENTORY.value: {
            "name": "Inventory Data Mapping",
            "description": "Standard mapping for inventory stock data",
            "fields": [
                {"target_field": "sku", "target_label": "SKU ID", "target_type": "text", "is_required": True},
                {"target_field": "warehouse", "target_label": "Warehouse ID", "target_type": "text", "is_required": True},
                {"target_field": "stock", "target_label": "Stock Quantity", "target_type": "number", "is_required": True},
                {"target_field": "reorder_level", "target_label": "Reorder Level", "target_type": "number", "is_required": False},
                {"target_field": "last_updated", "target_label": "Last Updated", "target_type": "date", "is_required": False},
            ]
        },
        DataCategory.SUPPLIER.value: {
            "name": "Supplier Data Mapping",
            "description": "Standard mapping for supplier data",
            "fields": [
                {"target_field": "supplier", "target_label": "Supplier Name", "target_type": "text", "is_required": True},
                {"target_field": "sku", "target_label": "SKU ID", "target_type": "text", "is_required": True},
                {"target_field": "price", "target_label": "Unit Price", "target_type": "number", "is_required": True},
                {"target_field": "lead_time", "target_label": "Lead Time (Days)", "target_type": "number", "is_required": False},
                {"target_field": "min_order", "target_label": "Min Order Qty", "target_type": "number", "is_required": False},
            ]
        },
        DataCategory.PRODUCTS.value: {
            "name": "Product Data Mapping",
            "description": "Standard mapping for product master data",
            "fields": [
                {"target_field": "sku", "target_label": "SKU ID", "target_type": "text", "is_required": True},
                {"target_field": "name", "target_label": "Product Name", "target_type": "text", "is_required": True},
                {"target_field": "category", "target_label": "Category", "target_type": "text", "is_required": True},
                {"target_field": "price", "target_label": "Unit Price", "target_type": "number", "is_required": True},
            ]
        },
    }
    
    # Field synonyms for auto-mapping
    FIELD_SYNONYMS = {
        "sku": ["sku", "sku_id", "product_id", "product", "item_id", "code", "item_code"],
        "date": ["date", "order_date", "sale_date", "transaction_date", "created_at", "updated_at", "timestamp"],
        "warehouse": ["warehouse", "warehouse_id", "location", "store", "facility", "depot"],
        "region": ["region", "area", "territory", "zone", "district", "state"],
        "country": ["country", "country_set", "nation", "iso_code", "country_code"],
        "order_id": ["order_id", "order_number", "order_no", "invoice_id", "transaction_id", "reference"],
        "unit_price": ["unit_price", "price", "cost", "selling_price", "amount", "item_price"],
        "order_total": ["order_total", "total", "total_amount", "grand_total", "invoice_total", "order_amount"],
        "demand": ["demand", "demand_qty", "quantity", "qty", "units_demanded", "requested"],
        "units": ["units", "units_sold", "sold_units", "qty_sold", "quantity_sold", "sales_qty"],
        "supplier": ["supplier", "vendor", "provider", "vendor_name", "manufacturer"],
        "lead_time": ["lead_time", "delivery_time", "processing_time", "days", "delivery_days"],
        "min_order": ["min_order", "minimum_order", "min_qty", "minimum_quantity", "moq"],
        "stock": ["stock", "inventory", "qty_on_hand", "available", "stock_qty", "on_hand"],
        "reorder_level": ["reorder_level", "reorder_point", "safety_stock", "min_stock", "reorder"],
        "name": ["name", "product_name", "item_name", "title", "description", "product"],
        "category": ["category", "type", "class", "group", "department", "product_type"],
        "last_updated": ["last_updated", "updated_at", "modified", "last_modified"],
    }

    @staticmethod
    def is_database_source(ds: DataSource) -> bool:
        """Check if a data source is a database type."""
        return ds.type == DataSourceType.DATABASE

    @staticmethod
    def get_providers() -> List[Dict[str, Any]]:
        """Get available database providers."""
        result = []
        for provider, config in DatabaseSetupService.PROVIDER_CONFIGS.items():
            result.append({
                "provider": provider.value,
                "label": config["label"],
                "default_port": config["default_port"],
                "driver": config["driver"],
                "icon": config["icon"],
                "is_sqlite": provider == DatabaseProvider.SQLITE,
            })
        return result

    @staticmethod
    def get_provider_config(provider: DatabaseProvider) -> Dict[str, Any]:
        """Get configuration for a specific provider."""
        return DatabaseSetupService.PROVIDER_CONFIGS.get(provider, {})

    @staticmethod
    def create_connection_string(
        provider: DatabaseProvider,
        host: str,
        port: int,
        database_name: str,
        username: str,
        password: str
    ) -> str:
        """Create a connection string for the given provider."""
        config = DatabaseSetupService.get_provider_config(provider)
        template = config.get("connection_template", "")
        
        if not template:
            raise ValueError(f"No connection template for provider: {provider}")
        
        # For SQLite, handle differently
        if provider == DatabaseProvider.SQLITE:
            return f"sqlite:///{database_name}"
        
        return template.format(
            username=username,
            password=password,
            host=host,
            port=port,
            database_name=database_name,
        )

    @staticmethod
    def test_connection(
        provider: DatabaseProvider,
        host: str,
        port: int,
        database_name: str,
        username: str,
        password: str
    ) -> Dict[str, Any]:
        """Test database connection."""
        import time
        start_time = time.time()
        
        try:
            # For SQLite, just check if the file exists or can be created
            if provider == DatabaseProvider.SQLITE:
                import os
                if os.path.exists(database_name) or database_name == ":memory:":
                    return {
                        "success": True,
                        "message": "Connected to SQLite database",
                        "response_time": time.time() - start_time,
                    }
                else:
                    # SQLite will create the file, so it's still a success
                    return {
                        "success": True,
                        "message": f"SQLite database will be created at: {database_name}",
                        "response_time": time.time() - start_time,
                    }
            
            # Create connection string
            connection_string = DatabaseSetupService.create_connection_string(
                provider, host, port, database_name, username, password
            )
            
            # Test connection
            engine = create_engine(connection_string, connect_args={"timeout": 10})
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            
            engine.dispose()
            
            return {
                "success": True,
                "message": f"Connected to {provider.value} database '{database_name}'",
                "response_time": time.time() - start_time,
                "details": {
                    "host": host,
                    "port": port,
                    "database": database_name,
                }
            }
            
        except Exception as e:
            logger.error(f"Connection test failed: {str(e)}")
            return {
                "success": False,
                "message": f"Connection failed: {str(e)}",
                "response_time": time.time() - start_time,
            }

    @staticmethod
    def get_tables(db: Session, datasource_id: int) -> List[Dict[str, Any]]:
        """Get tables from a database data source."""
        ds = db.query(DataSource).filter(DataSource.id == datasource_id).first()
        if not ds:
            return []
        
        if not DatabaseSetupService.is_database_source(ds):
            return []
        
        try:
            # Build connection string
            connection_string = DatabaseSetupService.create_connection_string(
                ds.provider,
                ds.host or "",
                ds.port or 0,
                ds.database_name or "",
                ds.username or "",
                ds.password or "",
            )
            
            engine = create_engine(connection_string)
            inspector = inspect(engine)
            
            tables = []
            for table_name in inspector.get_table_names():
                columns = []
                for col in inspector.get_columns(table_name):
                    columns.append({
                        "name": col["name"],
                        "type": str(col["type"]),
                    })
                
                tables.append({
                    "name": table_name,
                    "columns": columns,
                    "row_count": None,  # Optional: could fetch row count
                    "selected": False,
                })
            
            engine.dispose()
            return tables
            
        except Exception as e:
            logger.error(f"Error getting tables: {str(e)}")
            return []

    @staticmethod
    def get_table_preview(
        db: Session,
        datasource_id: int,
        table_name: str,
        limit: int = 20
    ) -> Dict[str, Any]:
        """Get preview of table data."""
        ds = db.query(DataSource).filter(DataSource.id == datasource_id).first()
        if not ds:
            return {"error": "Data source not found"}
        
        if not DatabaseSetupService.is_database_source(ds):
            return {"error": "Not a database source"}
        
        try:
            connection_string = DatabaseSetupService.create_connection_string(
                ds.provider,
                ds.host or "",
                ds.port or 0,
                ds.database_name or "",
                ds.username or "",
                ds.password or "",
            )
            
            engine = create_engine(connection_string)
            
            with engine.connect() as conn:
                result = conn.execute(text(f"SELECT * FROM {table_name} LIMIT {limit}"))
                columns = result.keys()
                rows = [dict(zip(columns, row)) for row in result.fetchall()]
            
            engine.dispose()
            
            return {
                "table_name": table_name,
                "columns": list(columns),
                "rows": rows,
                "row_count": len(rows),
            }
            
        except Exception as e:
            logger.error(f"Error getting table preview: {str(e)}")
            return {"error": str(e)}

    @staticmethod
    def auto_map_fields(
        source_columns: List[Dict[str, str]],
        data_category: str
    ) -> List[FieldMapping]:
        """Auto-map source columns to target fields."""
        template = DatabaseSetupService.FIELD_TEMPLATES.get(data_category)
        if not template:
            return []
        
        mappings = []
        source_col_names = [col["name"].lower() for col in source_columns]
        
        for field_template in template["fields"]:
            target_field = field_template["target_field"]
            target_label = field_template["target_label"]
            target_type = field_template["target_type"]
            is_required = field_template["is_required"]
            
            # Find matching source column
            source_column = None
            source_type = None
            confidence = 0.0
            
            synonyms = DatabaseSetupService.FIELD_SYNONYMS.get(target_field, [target_field])
            
            for col in source_columns:
                col_name = col["name"].lower()
                col_type = col.get("type", "text")
                
                # Check for exact match
                if col_name == target_field:
                    source_column = col["name"]
                    source_type = col_type
                    confidence = 1.0
                    break
                
                # Check for synonym match
                if col_name in synonyms:
                    if confidence < 0.9:
                        source_column = col["name"]
                        source_type = col_type
                        confidence = 0.9
                    continue
                
                # Check for partial match
                if confidence < 0.6:
                    for syn in synonyms:
                        if syn in col_name or col_name in syn:
                            source_column = col["name"]
                            source_type = col_type
                            confidence = 0.6
                            break
            
            mappings.append(FieldMapping(
                target_field=target_field,
                target_label=target_label,
                target_type=target_type,
                source_column=source_column,
                source_type=source_type,
                is_required=is_required,
                mapping_confidence=confidence,
            ))
        
        return mappings

    @staticmethod
    def get_field_mapping_preview(
        db: Session,
        datasource_id: int,
        table_name: str,
        data_category: str
    ) -> Dict[str, Any]:
        """Get field mapping preview with auto-mapped fields."""
        # Get table columns
        tables = DatabaseSetupService.get_tables(db, datasource_id)
        table_columns = None
        for table in tables:
            if table["name"] == table_name:
                table_columns = table["columns"]
                break
        
        if not table_columns:
            return {"error": "Table not found"}
        
        # Auto-map fields
        mappings = DatabaseSetupService.auto_map_fields(table_columns, data_category)
        
        # Get sample data
        sample_data = DatabaseSetupService.get_table_preview(db, datasource_id, table_name, limit=3)
        
        # Add sample values to mappings
        if "rows" in sample_data and sample_data["rows"]:
            for mapping in mappings:
                if mapping.source_column:
                    values = []
                    for row in sample_data["rows"]:
                        if mapping.source_column in row:
                            values.append(row[mapping.source_column])
                    if values:
                        # Just store the first value as sample
                        pass
        
        matched_count = sum(1 for m in mappings if m.source_column)
        total_fields = len(mappings)
        
        return {
            "table_name": table_name,
            "data_category": data_category,
            "available_columns": table_columns,
            "mappings": [m.dict() for m in mappings],
            "matched_count": matched_count,
            "total_fields": total_fields,
            "completion_percentage": (matched_count / total_fields * 100) if total_fields > 0 else 0,
            "sample_data": sample_data.get("rows", [])[:3] if "rows" in sample_data else [],
        }

    @staticmethod
    def save_field_mappings(
        db: Session,
        datasource_id: int,
        table_name: str,
        mappings: List[FieldMapping],
        data_category: str,
        save_as_template: bool = False,
        template_name: Optional[str] = None
    ) -> Optional[DataSource]:
        """Save field mappings for a database source."""
        ds = db.query(DataSource).filter(DataSource.id == datasource_id).first()
        if not ds:
            return None
        
        if not DatabaseSetupService.is_database_source(ds):
            return None
        
        # Initialize column mappings if needed
        if not ds.column_mappings:
            ds.column_mappings = {}
        
        # Store mappings
        ds.column_mappings[table_name] = {
            "data_category": data_category,
            "mappings": [m.dict() for m in mappings],
            "mapped_at": datetime.utcnow().isoformat(),
        }
        
        # Save as template if requested
        if save_as_template and template_name:
            ds.template_name = template_name
            ds.template_data = {
                "name": template_name,
                "data_category": data_category,
                "provider": ds.provider.value if ds.provider else None,
                "mappings": [m.dict() for m in mappings],
                "created_at": datetime.utcnow().isoformat(),
            }
        
        # Update setup step
        ds.setup_step = DataSourceSetupStep.FINALIZE.value
        ds.data_category = data_category
        
        db.commit()
        db.refresh(ds)
        
        return ds

    @staticmethod
    def finalize_setup(
        db: Session,
        datasource_id: int,
        name: str,
        sync_frequency: str = "manual",
        data_category: str = None,
        table_mappings: Dict[str, List[FieldMapping]] = None
    ) -> Dict[str, Any]:
        """Finalize database source setup."""
        ds = db.query(DataSource).filter(DataSource.id == datasource_id).first()
        if not ds:
            return {"error": "Data source not found"}
        
        if not DatabaseSetupService.is_database_source(ds):
            return {"error": "Not a database source"}
        
        # Update basic info
        ds.name = name
        ds.sync_frequency = sync_frequency
        if data_category:
            ds.data_category = data_category
        
        # Save table mappings
        if table_mappings:
            for table_name, mappings in table_mappings.items():
                if not ds.column_mappings:
                    ds.column_mappings = {}
                ds.column_mappings[table_name] = {
                    "data_category": data_category or ds.data_category,
                    "mappings": [m.dict() for m in mappings],
                    "mapped_at": datetime.utcnow().isoformat(),
                }
        
        # Mark setup as completed
        ds.setup_completed = True
        ds.setup_step = DataSourceSetupStep.COMPLETED.value
        ds.status = "idle"
        ds.health = "unknown"
        ds.is_enabled = True
        
        db.commit()
        db.refresh(ds)
        
        return {
            "data_source": ds,
            "message": "Database source setup completed successfully",
            "next_steps": [
                "View data source in the list",
                "Set up automated sync schedule",
                "Monitor data ingestion",
                "View imported data in raw tables"
            ]
        }

    @staticmethod
    def get_field_template(data_category: str) -> Dict[str, Any]:
        """Get the field mapping template for a specific data category."""
        return DatabaseSetupService.FIELD_TEMPLATES.get(data_category, {})

    @staticmethod
    def get_all_field_templates() -> Dict[str, Any]:
        """Get all field mapping templates."""
        return DatabaseSetupService.FIELD_TEMPLATES