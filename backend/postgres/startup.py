"""Allowlisted startup diagnostics; no arbitrary exception messages or DSNs."""
import re
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from backend.postgres.database import RuntimeValidationError


def diagnostic(error, stage):
    sqlstate = getattr(error, 'sqlstate', None)
    sqlstate = sqlstate if isinstance(sqlstate, str) and re.fullmatch(r'[0-9A-Z]{5}', sqlstate) else None
    if isinstance(error, RuntimeValidationError) and error.code in {
        'unsafe_runtime_role','migration_missing','migration_checksum_mismatch','unsafe_cleanup_grant','unsafe_notification_grant',
    }:
        code = error.code
    elif isinstance(error, PoolTimeout): code = 'pool_timeout'
    elif sqlstate == '42501': code = 'database_permission_denied'
    elif sqlstate in {'42P01','42883','3F000'}: code = 'schema_incomplete'
    elif sqlstate in {'28P01','28000'}: code = 'database_authentication_failed'
    elif sqlstate == '53300': code = 'connection_limit_reached'
    elif isinstance(error, OperationalError): code = 'database_connection_failed'
    elif isinstance(error, ImportError): code = 'startup_dependency_missing'
    elif stage in {'configuration','runtime_configuration','notification_dispatch_configuration','cleanup_configuration'} and isinstance(error, (ValueError, RuntimeError)): code = 'invalid_database_configuration'
    elif stage in {'notification_dispatch_validation','cleanup_validation'} and isinstance(error, RuntimeError): code = 'maintenance_identity_invalid'
    elif stage == 'scheduler_configuration' and isinstance(error, (ValueError, RuntimeError)): code = 'invalid_worker_configuration'
    else: code = 'unexpected_error'
    return code, sqlstate or 'unavailable'
