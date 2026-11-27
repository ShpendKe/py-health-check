"""Tests for the DNS health check."""

import datetime
from unittest import mock

import dns
import pytest

from py_health_check.dns import DNS
from py_health_check.exceptions import ServiceUnavailable


class TestDNS:
    """Test the DNS health check."""

    @pytest.mark.asyncio
    async def test_run_check__dns_working(self):
        """DNS resolution completes successfully for localhost."""
        check = DNS(hostname="github.com")
        result = await check.get_result()
        assert result.error is None

    @pytest.mark.asyncio
    async def test_run_check__custom_nameservers(self):
        """DNS resolution completes successfully for localhost."""
        check = DNS(hostname="github.com", nameservers=["9.9.9.9"])
        result = await check.get_result()
        assert result.error is None

    @pytest.mark.asyncio
    async def test_run_check__custom_record_type(self):
        """DNS resolution completes successfully for localhost."""
        check = DNS(hostname="github.com", record_type=dns.rdatatype.MX)
        result = await check.get_result()
        assert result.error is None

    @pytest.mark.asyncio
    async def test_run_check__custom_record_type_str(self):
        """DNS resolution completes successfully for localhost."""
        check = DNS(hostname="github.com", record_type="A")
        result = await check.get_result()
        assert result.error is None


class TestDNSExceptionHandling:
    """Test DNS exception handling for uncovered code paths."""

    @pytest.mark.asyncio
    async def test_check_status__nonexistent_hostname(self):
        """Raise ServiceUnavailable when hostname does not exist."""
        check = DNS(hostname="this-domain-does-not-exist-12345.invalid")
        result = await check.get_result()
        assert result.error is not None
        assert "does not exist" in str(result.error)

    @pytest.mark.asyncio
    async def test_check_status__no_answer(self):
        """Raise ServiceUnavailable when DNS returns no answer for A record."""
        # Test with a hostname that has no A record (MX-only domain for example)
        # Using a TXT-only record subdomain or similar
        check = DNS(hostname="_dmarc.github.com")
        result = await check.get_result()
        assert result.error is not None
        # Will get either no answer or NXDOMAIN
        error_msg = str(result.error).lower()
        assert "no answer" in error_msg or "does not exist" in error_msg

    @pytest.mark.asyncio
    async def test_check_status__timeout(self):
        """Raise ServiceUnavailable when DNS query times out."""
        # Use a very short timeout to trigger timeout error
        check = DNS(
            hostname="example.com",
            timeout=datetime.timedelta(microseconds=1),
        )
        result = await check.get_result()
        assert result.error is not None
        assert "timeout" in str(result.error).lower()

    @pytest.mark.asyncio
    async def test_check_status__not_a_nameserver(self):
        """Raise ServiceUnavailable when nameserver is unreachable."""
        # Use an invalid/unreachable nameserver
        check = DNS(hostname="example.com", nameservers=["192.0.2.1"])
        result = await check.get_result()
        assert result.error is not None
        # Could be timeout or no nameservers error
        error_msg = str(result.error).lower()
        assert "timeout" in error_msg or "nameserver" in error_msg

    @pytest.mark.asyncio
    async def test_check_status__no_nameservers(self):
        """Raise ServiceUnavailable when nameserver is unreachable."""
        # Use an invalid/unreachable nameserver
        check = DNS(hostname="example.com", nameservers=[])
        result = await check.get_result()
        assert result.error is not None
        # Could be timeout or no nameservers error
        error_msg = str(result.error).lower()
        assert "timeout" in error_msg or "nameserver" in error_msg

    @pytest.mark.asyncio
    async def test_check_status__dns_exception(self):
        """Raise ServiceUnavailable on general DNS exception."""
        import dns.exception

        with mock.patch(
            "py_health_check.dns.dns.asyncresolver.Resolver"
        ) as mock_resolver_class:
            mock_resolver = mock.MagicMock()
            mock_resolver_class.return_value = mock_resolver
            mock_resolver.resolve = mock.AsyncMock(
                side_effect=dns.exception.DNSException("DNS error")
            )

            check = DNS(hostname="example.com")
            result = await check.get_result()
            assert result.error is not None
            assert isinstance(result.error, ServiceUnavailable)
            assert "DNS resolution failed" in str(result.error)
