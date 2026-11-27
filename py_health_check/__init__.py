"""Check the health of the services your Python app depends on, with any or no web framework."""

from .base import HealthCheck, HealthCheckResult

__version__ = "0.1.0"

__all__ = [
    "HealthCheck",
    "HealthCheckResult",
    "__version__",
]
