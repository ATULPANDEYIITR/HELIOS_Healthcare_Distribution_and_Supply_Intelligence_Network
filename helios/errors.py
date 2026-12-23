"""Domain exceptions exposed by the HELIOS service layer."""


class HeliosError(Exception):
    """Base class for expected application errors."""


class ValidationError(HeliosError):
    """Raised when an input value violates a domain rule."""


class NotFoundError(HeliosError):
    """Raised when a requested product, site, or stock record is absent."""


class InsufficientStockError(HeliosError):
    """Raised when a stock operation cannot be fulfilled in full."""


class ConflictError(HeliosError):
    """Raised when an operation conflicts with an existing lot or identity."""
