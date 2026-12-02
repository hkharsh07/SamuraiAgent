"""Database module for Desktop Automation Agent."""

from .schema import (
    DatabaseConnection,
    DatabaseInitializer,
    DatabaseSchema,
    TransactionManager,
    initialize_database,
    get_default_connection,
    get_transaction_manager,
    DEFAULT_DB_PATH,
)

__all__ = [
    "DatabaseConnection",
    "DatabaseInitializer",
    "DatabaseSchema",
    "TransactionManager",
    "initialize_database",
    "get_default_connection",
    "get_transaction_manager",
    "DEFAULT_DB_PATH",
]
