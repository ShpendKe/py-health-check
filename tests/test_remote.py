"""Tests for the RemoteCheck health check."""

from unittest import mock

import httpx
import pytest

from py_health_check import __version__
from py_health_check.exceptions import (
    RemoteServiceReturnedUnexpectedResultError,
    RemoteServiceUnavailableError,
    ServiceUnavailable,
)
from py_health_check.remote import RemoteCheck


class TestRemoteCheck:
    """Test the RemoteCheck health check."""

    @staticmethod
    def _response(status, body=None):
        response = mock.MagicMock()
        response.status_code = status
        response.json.return_value = body
        return response

    @staticmethod
    def _client(response):
        client = mock.MagicMock()
        client.get = mock.AsyncMock(return_value=response)
        client.__aenter__.return_value = client
        return client

    @pytest.mark.asyncio
    async def test_run_check__all_ok(self):
        """Report no error when every remote check is OK."""
        response = self._response(200, {"Database": "OK", "Cache": "OK"})
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            client = self._client(response)
            mock_client.return_value = client
            check = RemoteCheck(url="https://example.com/health/")
            result = await check.get_result()

        assert result.error is None
        response.json.assert_not_called()
        client.get.assert_awaited_once_with("https://example.com/health/")
        assert mock_client.call_args.kwargs["headers"] == {
            "Accept": "application/json",
            "User-Agent": f"py-health-check@{__version__}",
        }
        assert mock_client.call_args.kwargs["timeout"] == 10.0
        assert mock_client.call_args.kwargs["follow_redirects"] is True

    @pytest.mark.asyncio
    async def test_run_check__warning_body(self):
        """Ignore warning text in a successful response."""
        response = self._response(200, {"Database": "Warning: slow", "Cache": "OK"})
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert result.error is None
        response.json.assert_not_called()

    @pytest.mark.asyncio
    async def test_run_check__auth_token(self):
        """Send the auth token as a bearer token."""
        response = self._response(200, {"Database": "OK"})
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            check = RemoteCheck(
                url="https://example.com/health/",
                auth_token="secret",
            )
            result = await check.get_result()

        assert result.error is None
        assert (
            mock_client.call_args.kwargs["headers"]["Authorization"] == "Bearer secret"
        )

    @pytest.mark.parametrize("status", [500, 503])
    @pytest.mark.asyncio
    async def test_run_check__server_error(self, status):
        """Raise ServiceUnavailable for a 5xx response."""
        response = self._response(status, {"Database": "Unavailable: down"})
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, RemoteServiceUnavailableError)
        assert str(result.error) == (
            f"Unavailable: Remote health check returned HTTP {status}\n"
            "Database: Unavailable: down"
        )

    @pytest.mark.parametrize("status", [400, 404])
    @pytest.mark.asyncio
    async def test_run_check__client_error(self, status):
        """Raise ServiceReturnedUnexpectedResult for a 4xx response."""
        response = self._response(status, {"detail": "error"})
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, RemoteServiceReturnedUnexpectedResultError)
        assert str(result.error) == (
            f"Unexpected Result: Remote health check returned HTTP {status}"
        )

    @pytest.mark.asyncio
    async def test_run_check__unexpected_status(self):
        """Raise ServiceReturnedUnexpectedResult for any other non-2xx response."""
        response = self._response(302)
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, RemoteServiceReturnedUnexpectedResultError)
        assert str(result.error) == (
            "Unexpected Result: Remote health check returned HTTP 302"
        )

    @pytest.mark.asyncio
    async def test_run_check__ignores_invalid_body(self):
        """Do not parse a response body that is not valid JSON."""
        response = self._response(200)
        response.json.side_effect = ValueError("invalid json")
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert result.error is None
        response.json.assert_not_called()

    @pytest.mark.asyncio
    async def test_run_check__server_error_with_invalid_body(self):
        """Raise ServiceReturnedUnexpectedResult when an error body is not valid JSON."""
        response = self._response(500)
        response.json.side_effect = ValueError("invalid json")
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, RemoteServiceReturnedUnexpectedResultError)
        assert str(result.error) == (
            "Unexpected Result: Remote health check returned HTTP 500"
        )

    @pytest.mark.asyncio
    async def test_run_check__server_error_with_non_object_body(self):
        """Raise ServiceReturnedUnexpectedResult when an error body is not an object."""
        response = self._response(500, ["down"])
        with mock.patch("py_health_check.remote.httpx.AsyncClient") as mock_client:
            mock_client.return_value = self._client(response)
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, RemoteServiceReturnedUnexpectedResultError)
        assert str(result.error) == (
            "Unexpected Result: Remote health check returned HTTP 500"
        )

    @pytest.mark.asyncio
    async def test_run_check__connection_error(self):
        """Raise ServiceUnavailable when the URL is unreachable."""
        client = self._client(None)
        client.get.side_effect = httpx.ConnectError("Connection refused")
        with mock.patch(
            "py_health_check.remote.httpx.AsyncClient", return_value=client
        ):
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, ServiceUnavailable)
        assert "Failed to reach URL: Connection refused" in str(result.error)

    @pytest.mark.asyncio
    async def test_run_check__timeout(self):
        """Raise ServiceUnavailable when the request times out."""
        client = self._client(None)
        client.get.side_effect = httpx.TimeoutException("Timed out")
        with mock.patch(
            "py_health_check.remote.httpx.AsyncClient", return_value=client
        ):
            result = await RemoteCheck(url="https://example.com/health/").get_result()

        assert isinstance(result.error, ServiceUnavailable)
        assert "Request timed out" in str(result.error)

    def test_repr__url(self):
        """Show the URL when no label is set."""
        check = RemoteCheck(url="https://example.com/health/")
        assert repr(check) == "RemoteCheck(url='https://example.com/health/')"

    def test_repr__label(self):
        """Show the label instead of the URL."""
        check = RemoteCheck(url="https://example.com/health/", label="example")
        assert repr(check) == "RemoteCheck(label='example')"
        assert check.url not in repr(check)

    def test_repr__auth_token(self):
        """Exclude the auth token from the representation."""
        check = RemoteCheck(url="https://example.com/health/", auth_token="secret")
        assert "secret" not in repr(check)

    def test_labels__url(self):
        """Exclude the URL from labels."""
        check = RemoteCheck(url="https://example.com/health/")
        assert check.labels == {"check": "RemoteCheck"}

    def test_labels__auth_token(self):
        """Exclude the auth token from labels."""
        check = RemoteCheck(url="https://example.com/health/", auth_token="secret")
        assert check.labels == {"check": "RemoteCheck"}

    def test_labels__label(self):
        """Include the label in labels."""
        check = RemoteCheck(url="https://example.com/health/", label="example")
        assert check.labels == {"check": "RemoteCheck", "label": "example"}
