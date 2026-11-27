"""DNS health check."""

import dataclasses
import datetime
import logging
import socket
import typing

import dns.asyncresolver
from dns.nameserver import Nameserver

from py_health_check.base import HealthCheck
from py_health_check.exceptions import ServiceUnavailable

logger = logging.getLogger(__name__)


@dataclasses.dataclass
class DNS(HealthCheck):
    """
    Check DNS resolution by resolving the server's hostname.

    Verifies that DNS resolution is working using the system's configured
    DNS servers, as well as nameserver resolution for the provided hostname.

    Args:
        hostname: The hostname to resolve.
        timeout: DNS query timeout.
        nameservers: Optional list of nameservers to use for DNS resolution.
        record_type: DNS record type to query (default is A record).

    """

    hostname: str = dataclasses.field(default_factory=socket.gethostname)
    timeout: datetime.timedelta = dataclasses.field(
        default=datetime.timedelta(seconds=5), repr=False
    )
    nameservers: typing.Sequence[str | Nameserver] = dataclasses.field(
        default_factory=lambda: dns.resolver.get_default_resolver().nameservers
    )
    record_type: str | dns.rdatatype.RdataType = dataclasses.field(
        default=dns.rdatatype.A
    )

    async def run(self):
        logger.debug("Attempting to resolve hostname: %s", self.hostname)

        resolver = dns.asyncresolver.Resolver()
        resolver.lifetime = self.timeout.total_seconds()
        resolver.nameservers = [*self.nameservers]

        try:
            # Perform DNS resolution (A record by default)
            answers = await resolver.resolve(self.hostname, self.record_type)
        except dns.resolver.NXDOMAIN as e:
            msg = f"DNS resolution failed: hostname {self.hostname} does not exist"
            raise ServiceUnavailable(msg) from e
        except dns.resolver.NoAnswer as e:
            msg = f"DNS resolution failed: no answer for {self.hostname}"
            raise ServiceUnavailable(msg) from e
        except dns.resolver.Timeout as e:
            msg = f"DNS resolution failed: timeout resolving {self.hostname}"
            raise ServiceUnavailable(msg) from e
        except dns.resolver.NoNameservers as e:
            msg = "DNS resolution failed: no nameservers available"
            raise ServiceUnavailable(msg) from e
        except dns.exception.DNSException as e:
            msg = f"DNS resolution failed: {e}"
            raise ServiceUnavailable(msg) from e
        else:
            logger.debug(
                "Successfully resolved %s to %s",
                self.hostname,
                [str(rdata) for rdata in answers],
            )
