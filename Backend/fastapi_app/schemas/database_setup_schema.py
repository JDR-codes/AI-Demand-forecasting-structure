# fastapi_app/schemas/database_setup_schema.py
from pydantic import BaseModel, field_validator
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum


class DatabaseProvider(str, Enum):
    MYSQL = "MYSQL"
    POSTGRES = "POSTGRES"
    SQL_SERVER = "SQL_SERVER"
    ORACLE = "ORACLE"
    MONGODB = "MONGODB"
    SQLITE = "SQLITE"


class DataCategory(str, Enum):
    SALES = "sales"
    INVENTORY = "inventory"
    SUPPLIER = "supplier"
    PRODUCTS = "products"


class DatabaseConnectionDetails(BaseModel):
    host: str
    port: int
    database_name: str
    username: str
    password: str
    
    @field_validator("port")
    @classmethod
    def validate_port(cls, v):
        if v < 1 or v > 65535:
            raise ValueError("Port must be between 1 and 65535")
        return v


class ConnectionTestRequest(BaseModel):
    provider: DatabaseProvider
    host: str
    port: int
    database_name: str
    username: str
    password: str


class ConnectionTestResponse(BaseModel):
    success: bool
    message: str
    response_time: Optional[float] = None
    details: Optional[Dict[str, Any]] = None


class SelectTablesRequest(BaseModel):
    datasource_id: int
    selected_tables: List[str]
    data_category: DataCategory


class FieldMapping(BaseModel):
    target_field: str
    target_label: str
    target_type: str
    source_column: Optional[str] = None
    source_type: Optional[str] = None
    is_required: bool = True
    mapping_confidence: Optional[float] = None


class FieldMappingRequest(BaseModel):
    datasource_id: int
    table_name: str
    mappings: List[FieldMapping]
    data_category: DataCategory
    save_as_template: bool = False
    template_name: Optional[str] = None


class FinalizeDatabaseSourceRequest(BaseModel):
    datasource_id: int
    name: str
    sync_frequency: Optional[str] = "manual"
    data_category: DataCategory
    table_mappings: Dict[str, List[FieldMapping]]


class DatabaseSourceSetupResponse(BaseModel):
    message: str
    data_source_id: int
    name: str
    provider: str
    selected_tables: List[str]
    data_category: DataCategory
    mappings_completed: int
    next_steps: List[str]