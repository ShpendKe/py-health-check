"""Run health checks and render their results, independent of any web framework."""

import asyncio
import dataclasses
import logging
import re
import timeit
import typing
from concurrent.futures import Executor

from py_health_check.base import HealthCheck, HealthCheckResult
from py_health_check.exceptions import HealthCheckError

logger = logging.getLogger("py_health_check")


class MediaType:
    """
    Sortable object representing HTTP's accept header.

    See also: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Accept
    """

    pattern = re.compile(
        r"""
          ^
          (?P<mime_type>
            (\w+|\*)                      # Media type, or wildcard
            /
            ([\w\d\-+.]+|\*)              # subtype, or wildcard
          )
          (
            \s*;\s*                       # parameter separator with optional whitespace
            q=                            # q is expected to be the first parameter, by RFC2616
            (?P<weight>
              1([.]0{1,3})?               # 1 with up to three digits of precision
              |
              0([.]\d{1,3})?              # 0.000 to 0.999 with optional precision
            )
          )?
          (
            \s*;\s*                       # parameter separator with optional whitespace
            [-!#$%&'*+.^_`|~0-9a-zA-Z]+   # any token from legal characters
            =
            [-!#$%&'*+.^_`|~0-9a-zA-Z]+   # any value from legal characters
          )*
          $
        """,
        re.VERBOSE,
    )

    def __init__(self, mime_type, weight=1.0):
        self.mime_type = mime_type
        self.weight = float(weight)

    @classmethod
    def from_string(cls, value):
        """Return single instance parsed from the given Accept-header string."""
        match = cls.pattern.search(value)
        if match is None:
            msg = f'"{value}" is not a valid media type'
            raise ValueError(msg)
        return cls(match.group("mime_type"), float(match.group("weight") or 1))

    @classmethod
    def parse_header(cls, value="*/*"):
        """Parse HTTP accept header and return instances sorted by weight."""
        yield from sorted(
            (
                cls.from_string(token.strip())
                for token in value.split(",")
                if token.strip()
            ),
            reverse=True,
        )

    def __str__(self):
        return f"{self.mime_type}; q={self.weight}"

    def __repr__(self):
        return f"{type(self).__name__}: {self.__str__()}"

    def __eq__(self, other):
        return self.weight == other.weight and self.mime_type == other.mime_type

    def __lt__(self, other):
        return self.weight.__lt__(other.weight)


def negotiate(accept_header: str, offers: typing.Mapping[str, str]) -> str | None:
    """
    Return the format that best matches the Accept header, or None.

    Media types with weight 0 are not acceptable (RFC 9110). Malformed entries
    are skipped, so a broken header from a client leads to HTTP 406, not an error.

    Args:
        accept_header: Value of the HTTP Accept header.
        offers: Media types, including wildcards like `*/*`, mapped to the
            format a framework renders for them.

    Examples:
        >>> negotiate("text/plain;q=0.5, application/json", {
        ...     "application/json": "json",
        ...     "text/plain": "text",
        ... })
        'json'

    """
    media_types = []
    for token in accept_header.split(","):
        if token := token.strip():
            try:
                media_types.append(MediaType.from_string(token))
            except ValueError:
                continue
    for media_type in sorted(media_types, reverse=True):
        if media_type.weight > 0 and media_type.mime_type in offers:
            return offers[media_type.mime_type]
    return None


def abnf_escape(value: str) -> str:
    r"""
    Escape ABNF OpenMetric labels according to RFC 5234 and RFC7405.

    Escapes backslashes, double quotes, and newlines as required by the spec:
    - Backslash (\) -> \\
    - Double quote (") -> \"
    - Line feed (\n) -> \n
    """
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def abnf_dumps(o: dict[str, str]) -> str:
    """Return ABNF OpenMetric labels as a string suitable for use in a metric name."""
    return ",".join(f'{key}="{abnf_escape(value)}"' for key, value in o.items())


@dataclasses.dataclass
class HealthReport:
    """Results of one run over all health checks."""

    results: list[HealthCheckResult]

    @property
    def is_healthy(self) -> bool:
        """Return whether no check reported an error or a warning."""
        return not any(result.error for result in self.results)

    @property
    def status_code(self) -> int:
        """Return the HTTP status code for the JSON and text formats."""
        return 200 if self.is_healthy else 500

    def to_dict(self) -> dict[str, str]:
        """Return one entry per check: its representation and "OK" or the error."""
        return {
            repr(result.check): "OK" if not result.error else str(result.error)
            for result in self.results
        }

    def to_text(self) -> str:
        """Return one line per check: its representation and "OK" or the error."""
        return "".join(
            f"{check}: {status}\n" for check, status in self.to_dict().items()
        )

    def to_openmetrics(self, prefix: str = "health_check") -> str:
        """
        Return the results in the OpenMetrics text format.

        Args:
            prefix: Prefix for every metric name.

        """
        lines = [
            f"# HELP {prefix}_status Health check status (1 = healthy, 0 = unhealthy)",
            f"# TYPE {prefix}_status gauge",
        ]
        lines += [
            f"{prefix}_status{{{abnf_dumps(result.check.labels)}}} {not result.error:d}"
            for result in self.results
        ]
        lines += [
            f"# HELP {prefix}_response_time_seconds Health check response time in seconds",
            f"# TYPE {prefix}_response_time_seconds gauge",
        ]
        lines += [
            f"{prefix}_response_time_seconds{{{abnf_dumps(result.check.labels)}}} {result.time_taken:.6f}"
            for result in self.results
        ]
        lines += [
            f"# HELP {prefix}_overall_status Overall health check status (1 = all healthy, 0 = at least one unhealthy)",
            f"# TYPE {prefix}_overall_status gauge",
            f"{prefix}_overall_status {self.is_healthy:d}",
            "# EOF",
        ]
        return "\n".join(lines) + "\n"


async def run_checks(
    checks: typing.Iterable[HealthCheck], executor: Executor | None = None
) -> HealthReport:
    """
    Run all checks concurrently and return their results.

    Args:
        checks: The health checks to run.
        executor: Executor for synchronous checks. None uses the event loop's
            default executor.

    """
    results = await asyncio.gather(*(_get_result(check, executor) for check in checks))
    return HealthReport(results=list(results))


async def _get_result(
    check: HealthCheck, executor: Executor | None
) -> HealthCheckResult:
    """
    Return one check's outcome, reporting an escaping exception as a failure.

    HealthCheck.get_result catches every error of run(). This guard covers
    subclasses that override get_result itself, so one broken check cannot
    break the whole report.
    """
    start = timeit.default_timer()
    try:
        return await check.get_result(executor)
    except HealthCheckError as exception:
        logger.warning("Health check %r failed", check, exc_info=exception)
        error = exception
    except Exception:
        logger.exception("Unexpected exception during health check")
        error = HealthCheckError("unknown error")
    return HealthCheckResult(
        check=check, error=error, time_taken=timeit.default_timer() - start
    )
