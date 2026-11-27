"""Tests for running checks and rendering their results."""

import dataclasses
import re

import pytest

from py_health_check.base import HealthCheck, HealthCheckResult
from py_health_check.exceptions import ServiceUnavailable, ServiceWarning
from py_health_check.report import (
    HealthReport,
    MediaType,
    abnf_dumps,
    abnf_escape,
    negotiate,
    run_checks,
)


@dataclasses.dataclass
class Passing(HealthCheck):
    async def run(self):
        pass


@dataclasses.dataclass
class Failing(HealthCheck):
    message: str = "down"

    def run(self):
        raise ServiceUnavailable(self.message)


class TestMediaType:
    def test_lt__equal_weight(self):
        """Equal weights do not satisfy less-than comparison."""
        assert not MediaType("*/*") < MediaType("*/*")
        assert not MediaType("*/*") < MediaType("*/*", 0.9)

    def test_lt__lesser_weight(self):
        """Lesser weight satisfies less-than comparison."""
        assert MediaType("*/*", 0.9) < MediaType("*/*")

    def test_str__default_weight(self):
        """Format string with default weight of 1.0."""
        assert str(MediaType("*/*")) == "*/*; q=1.0"

    def test_str__custom_weight(self):
        """Format string with custom weight."""
        assert str(MediaType("image/*", 0.6)) == "image/*; q=0.6"

    def test_repr__description(self):
        """Return descriptive representation."""
        assert repr(MediaType("*/*")) == "MediaType: */*; q=1.0"

    def test_eq__matching_values(self):
        """Equal media types compare as equal."""
        assert MediaType("*/*") == MediaType("*/*")

    def test_eq__different_weights(self):
        """Different weights make media types unequal."""
        assert MediaType("*/*", 0.9) != MediaType("*/*")

    valid_strings = [
        ("*/*", MediaType("*/*")),
        ("*/*; q=0.9", MediaType("*/*", 0.9)),
        ("*/*; q=0", MediaType("*/*", 0.0)),
        ("*/*; q=0.0", MediaType("*/*", 0.0)),
        ("*/*; q=0.1", MediaType("*/*", 0.1)),
        ("*/*; q=0.12", MediaType("*/*", 0.12)),
        ("*/*; q=0.123", MediaType("*/*", 0.123)),
        ("*/*; q=1.000", MediaType("*/*", 1.0)),
        ("*/*; q=1", MediaType("*/*", 1.0)),
        ("*/*;q=0.9", MediaType("*/*", 0.9)),
        ("*/* ;q=0.9", MediaType("*/*", 0.9)),
        ("*/* ; q=0.9", MediaType("*/*", 0.9)),
        ("*/* ;   q=0.9", MediaType("*/*", 0.9)),
        ("*/*;v=b3", MediaType("*/*")),
        ("*/*; q=0.5; v=b3", MediaType("*/*", 0.5)),
    ]

    @pytest.mark.parametrize(("type", "expected"), valid_strings)
    def test_from_string__valid(self, type, expected):
        """Parse valid media type strings."""
        assert MediaType.from_string(type) == expected

    @pytest.mark.parametrize(
        "mime_type",
        [
            "*/*;0.9",
            'text/html;z=""',
            "text/html; xxx",
            "text/html;  =a",
        ],
    )
    def test_from_string__invalid(self, mime_type):
        """Raise ValueError for invalid media type strings."""
        expected_error = f'"{mime_type}" is not a valid media type'
        with pytest.raises(ValueError, match=re.escape(expected_error)) as e:
            MediaType.from_string(mime_type)
        assert expected_error in str(e.value)

    def test_parse_header__default(self):
        """Parse default accept header."""
        assert list(MediaType.parse_header()) == [
            MediaType("*/*"),
        ]

    def test_parse_header__multiple_types(self):
        """Parse multiple types and sort by weight."""
        assert list(
            MediaType.parse_header(
                "text/html; q=0.1, application/xhtml+xml; q=0.1 ,application/json"
            )
        ) == [
            MediaType("application/json"),
            MediaType("text/html", 0.1),
            MediaType("application/xhtml+xml", 0.1),
        ]


OFFERS = {
    "application/json": "json",
    "application/*": "json",
    "text/plain": "text",
    "*/*": "json",
}


class TestNegotiate:
    @pytest.mark.parametrize(
        ("accept", "expected"),
        [
            ("*/*", "json"),
            ("application/json", "json"),
            ("text/plain", "text"),
            ("text/plain;q=0.5, application/json", "json"),
            ("application/json;q=0.1, text/plain", "text"),
            ("image/png, text/plain;q=0.2", "text"),
        ],
    )
    def test_negotiate__best_match(self, accept, expected):
        """Return the offered format with the highest weight."""
        assert negotiate(accept, OFFERS) == expected

    def test_negotiate__no_match(self):
        """Return None when no offer matches."""
        assert negotiate("image/png", OFFERS) is None

    def test_negotiate__zero_weight(self):
        """Ignore media types with weight 0."""
        assert negotiate("text/plain;q=0, image/png", OFFERS) is None

    def test_negotiate__malformed_entry(self):
        """Skip malformed entries instead of raising."""
        assert negotiate("text/html; xxx, text/plain", OFFERS) == "text"

    def test_negotiate__empty_header(self):
        """Return None for an empty header."""
        assert negotiate("", OFFERS) is None


class TestHealthReport:
    @staticmethod
    def _report(*errors, time_taken=0.5):
        return HealthReport(
            results=[
                HealthCheckResult(check=Passing(), error=error, time_taken=time_taken)
                for error in errors
            ]
        )

    def test_is_healthy__no_errors(self):
        """Report healthy and HTTP 200 when no check failed."""
        report = self._report(None)
        assert report.is_healthy
        assert report.status_code == 200

    @pytest.mark.parametrize("error", [ServiceUnavailable("x"), ServiceWarning("x")])
    def test_is_healthy__error_or_warning(self, error):
        """Report unhealthy and HTTP 500 on an error or a warning."""
        report = self._report(None, error)
        assert not report.is_healthy
        assert report.status_code == 500

    def test_is_healthy__empty(self):
        """Treat a report without checks as healthy."""
        assert HealthReport(results=[]).is_healthy

    def test_to_dict(self):
        """Map each check representation to OK or its error."""
        report = HealthReport(
            results=[
                HealthCheckResult(check=Passing(), error=None, time_taken=0),
                HealthCheckResult(
                    check=Failing(),
                    error=ServiceUnavailable("down"),
                    time_taken=0,
                ),
            ]
        )
        assert report.to_dict() == {
            repr(Passing()): "OK",
            repr(Failing()): "Unavailable: down",
        }

    def test_to_text(self):
        """Write one line per check."""
        report = HealthReport(
            results=[
                HealthCheckResult(check=Passing(), error=None, time_taken=0),
                HealthCheckResult(
                    check=Failing(),
                    error=ServiceUnavailable("down"),
                    time_taken=0,
                ),
            ]
        )
        assert report.to_text() == (
            f"{Passing()!r}: OK\n{Failing()!r}: Unavailable: down\n"
        )

    def test_to_openmetrics(self):
        """Write status, response time, and overall status metrics."""
        report = HealthReport(
            results=[
                HealthCheckResult(check=Passing(), error=None, time_taken=0.25),
                HealthCheckResult(
                    check=Failing(message='a"b'),
                    error=ServiceUnavailable("down"),
                    time_taken=1,
                ),
            ]
        )
        text = report.to_openmetrics()
        assert 'health_check_status{check="Passing"} 1\n' in text
        assert 'health_check_status{check="Failing",message="a\\"b"} 0\n' in text
        assert 'health_check_response_time_seconds{check="Passing"} 0.250000\n' in text
        assert "health_check_overall_status 0\n" in text
        assert text.endswith("# EOF\n")

    def test_to_openmetrics__prefix(self):
        """Use the given prefix for every metric name."""
        text = self._report(None).to_openmetrics(prefix="app")
        assert "app_overall_status 1\n" in text
        assert "health_check_" not in text


class TestRunChecks:
    @pytest.mark.asyncio
    async def test_run_checks(self):
        """Run every check and keep their order."""
        checks = [Passing(), Failing()]
        report = await run_checks(checks)
        assert [result.check for result in report.results] == checks
        assert report.results[0].error is None
        assert isinstance(report.results[1].error, ServiceUnavailable)

    @pytest.mark.asyncio
    async def test_run_checks__raising_get_result_override(self, caplog):
        """Report a check whose get_result override raises as unknown error."""

        class Broken(Passing):
            async def get_result(self, executor=None):
                msg = "broken override"
                raise RuntimeError(msg)

        report = await run_checks([Broken(), Passing()])
        assert report.to_dict() == {
            repr(Broken()): "Unknown Error: unknown error",
            repr(Passing()): "OK",
        }
        [record] = caplog.records
        assert record.getMessage() == "Unexpected exception during health check"
        assert record.exc_info[0] is RuntimeError

    @pytest.mark.asyncio
    async def test_run_checks__health_check_error_from_override(self):
        """Keep the message of a health check error that escapes get_result."""

        class Unavailable(Passing):
            async def get_result(self, executor=None):
                msg = "database down"
                raise ServiceUnavailable(msg)

        report = await run_checks([Unavailable()])
        assert report.to_dict() == {repr(Unavailable()): "Unavailable: database down"}

    @pytest.mark.asyncio
    async def test_run_checks__empty(self):
        """Return an empty, healthy report without checks."""
        report = await run_checks([])
        assert report.results == []
        assert report.is_healthy


def test_abnf_escape():
    """Escape backslashes, quotes, and newlines."""
    assert abnf_escape("simple") == "simple"
    assert abnf_escape(r"backslash\backslash") == "backslash\\\\backslash"
    assert abnf_escape('quote"test') == 'quote\\"test'
    assert abnf_escape("line\nbreak") == "line\\nbreak"


def test_abnf_dumps():
    """Join labels as comma-separated key-value pairs."""
    assert abnf_dumps({"a": "b"}) == 'a="b"'
    assert abnf_dumps({"a": "b", "c": "d"}) == 'a="b",c="d"'
    assert abnf_dumps({"a": 'b"c'}) == 'a="b\\"c"'
