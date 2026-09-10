from datetime import datetime
import enum

from sqlalchemy import Column, Integer, String, Float, DateTime, JSON, Text

from fastapi_app.db.session import Base


class ReportType(str, enum.Enum):
    EXECUTIVE_SUMMARY = "executive_summary"
    DEMAND_SUMMARY = "demand_summary"
    FORECAST_SUMMARY = "forecast_summary"
    MODEL_PERFORMANCE = "model_performance"
    INVENTORY_HEALTH = "inventory_health"
    STOCKOUT_RISK = "stockout_risk"
    SIMULATION_REPORT = "simulation_report"
    CUSTOM_REPORT = "custom_report"


class ReportStatus(str, enum.Enum):
    PENDING = "pending"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"


class ReportFormat(str, enum.Enum):
    JSON = "json"
    CSV = "csv"
    PDF = "pdf"
    EXCEL = "excel"


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    report_type = Column(String(50), nullable=False)
    status = Column(String(50), default=ReportStatus.PENDING, nullable=False)
    format = Column(String(20), default=ReportFormat.JSON, nullable=False)
    parameters = Column(JSON, nullable=True)       # filters used to generate
    data = Column(JSON, nullable=True)             # actual report payload
    description = Column(Text, nullable=True)      # report description from design UI
    file_size = Column(Integer, nullable=True)     # report file size in bytes
    page_count = Column(Integer, nullable=True)    # estimated number of pages
    summary = Column(Text, nullable=True)          # human-readable summary
    generated_by = Column(Integer, nullable=True)  # user id
    generated_at = Column(DateTime, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<Report(id={self.id}, type={self.report_type}, status={self.status})>"
