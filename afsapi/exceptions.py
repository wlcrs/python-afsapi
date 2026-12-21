"""Exception classes for the Frontier Silicon API library."""


class FSApiError(Exception):
    """Base exception for all Frontier Silicon API errors."""


class FSNodeBlockedError(FSApiError):
    """Exception raised when the device responds with FS_NODE_BLOCKED error."""


class FSNotImplementedError(FSApiError):
    """Exception raised when an API operation is not implemented."""


class FSRendererError(FSApiError):
    """Exception raised when the UPnP renderer answers with a SOAP fault."""

    def __init__(self, message: str, *, code: str, description: str) -> None:
        """Keep the UPnP error code and description next to the message."""
        super().__init__(message)
        self.code = code
        self.description = description


class FSConnectionError(FSApiError):
    """Exception raised when connection to the device fails."""


class OutOfRangeError(FSApiError):
    """Exception raised when a value is outside the valid range."""


class InvalidPinError(FSApiError):
    """Exception raised when the provided PIN is invalid."""


class InvalidSessionError(FSApiError):
    """Exception raised when the session is invalid or has expired."""
