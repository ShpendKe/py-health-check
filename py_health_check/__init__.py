"""Check the health of the services your Python app depends on, with any or no web framework."""

from .base import HealthCheck, HealthCheckResult
from .report import HealthReport, run_checks

__version__ = "0.1.0"

__all__ = [
    "HealthCheck",
    "HealthCheckResult",
    "HealthReport",
    "__version__",
    "run_checks",
]
