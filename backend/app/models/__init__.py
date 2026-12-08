# Import every model here so Alembic can discover all tables.
from app.models.alert import Alert, AlertEvent
from app.models.audit_event import AuditEvent
from app.models.dashboard_tile import DashboardTile
from app.models.data_connection import DataConnection
from app.models.dataset import Dataset
from app.models.dataset_version import DatasetVersion
from app.models.glossary_term import GlossaryTerm
from app.models.invitation import Invitation
from app.models.membership import Membership, Role
from app.models.organization import Organization
from app.models.query_log import QueryLog
from app.models.report_schedule import ReportSchedule
from app.models.user import User

__all__ = ["Alert", "AlertEvent", "AuditEvent", "DashboardTile", "DataConnection", "Dataset", "DatasetVersion", "GlossaryTerm", "Invitation", "Membership", "Organization", "QueryLog", "ReportSchedule", "Role", "User"]
