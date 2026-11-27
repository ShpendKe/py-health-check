"""Check another service through its health check endpoint."""

import dataclasses
import datetime

import httpx

from py_health_check import HealthCheck, __version__
from py_health_check.exceptions import (
    RemoteServiceReturnedUnexpectedResultError,
    RemoteServiceUnavailableError,
    ServiceUnavailable,
)


@dataclasses.dataclass
class RemoteCheck(HealthCheck):
    """
    Check a remote health check endpoint.

    The endpoint can be django-health-check or any adapter built on py-health-check.
    Report every non-2xx response as a single error. On HTTP 5xx, the error
    lists the failed checks from the JSON body.

    Args:
        url: Absolute URL of the remote health check.
        auth_token: Bearer token for an authenticated remote health check.
        label: Label that replaces the URL in the check representation.
        timeout: Request timeout.

    """

    url: str = dataclasses.field(repr=False)
    auth_token: str | None = dataclasses.field(default=None, repr=False)
    label: str | None = None
    timeout: datetime.timedelta = dataclasses.field(
        default=datetime.timedelta(seconds=10), repr=False
    )

    def __repr__(self) -> str:
        match self.label:
            case None:
                return f"{type(self).__name__}(url={self.url!r})"
            case label:
                return f"{type(self).__name__}(label={label!r})"

    async def run(self) -> None:
        headers = {
            "Accept": "application/json",
            "User-Agent": f"py-health-check@{__version__}",
        }
        if token := self.auth_token:
            headers["Authorization"] = f"Bearer {token}"

        async with httpx.AsyncClient(
            headers=headers,
            timeout=self.timeout.total_seconds(),
            follow_redirects=True,
        ) as client:
            try:
                response = await client.get(self.url)
            except httpx.TimeoutException as e:
                msg = "Request timed out"
                raise ServiceUnavailable(msg) from e
            except httpx.RequestError as e:
                msg = f"Failed to reach URL: {e}"
                raise ServiceUnavailable(msg) from e

        match response.status_code // 100:
            case 2:
                return
            case 5:
                raise RemoteServiceUnavailableError(response)
            case _:
                raise RemoteServiceReturnedUnexpectedResultError(response.status_code)
