class SupplierWatchException(Exception):
    """Base exception class for the SupplierWatch system."""
    def __init__(self, message: str = "An unexpected error occurred in SupplierWatch."):
        self.message = message
        super().__init__(self.message)

class IngestionException(SupplierWatchException):
    """Raised when fetching or loading raw data fails."""
    pass

class DatabaseException(SupplierWatchException):
    """Raised when database query or operation failures occur."""
    pass

class ConnectionException(SupplierWatchException):
    """Raised when external connections to APIs, Redis, or databases fail."""
    pass

class ValidationException(SupplierWatchException):
    """Raised when ingested article validation fails."""
    pass
