class ServiceError(Exception):
    """Transport-independent business error (HTTP and MCP can map it separately)."""


class AuthenticationError(ServiceError):
    pass


class NotFoundError(ServiceError):
    pass


class ForbiddenError(ServiceError):
    pass


class ValidationError(ServiceError):
    pass
