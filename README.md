# py-health-check

Check the health of the services your Python app depends on, with any web framework or none at all.

This package is the framework-independent core of
[django-health-check](https://github.com/codingjoe/django-health-check).
It contains the `HealthCheck` base class, the runner with timeouts, the exceptions,
and the checks that do not need Django. django-health-check builds its Django checks,
views, and management command on top of it.

> [!NOTE]
> Status: proposal. This repository shows how the core of django-health-check
> could live in its own package. It is not published on PyPI yet.

## Install

```bash
pip install py-health-check
pip install "py-health-check[redis,rss]"   # with optional checks
```

## Use

```python
import asyncio

from py_health_check.contrib.atlassian import GitHub
from py_health_check.contrib.rss import Azure
from py_health_check.dns import DNS


async def main():
    checks = [GitHub(component="Actions"), Azure(), DNS(hostname="example.com")]
    for result in await asyncio.gather(*(check.get_result() for check in checks)):
        print(result.check, "OK" if result.error is None else result.error)


asyncio.run(main())
```

A result has no error when the service is healthy. A `ServiceWarning` means the
service is degraded but still works. Any other `HealthCheckError` means the service is unavailable.

## Checks

| Module | Checks | Extra |
|---|---|---|
| `py_health_check.dns` | `DNS` | |
| `py_health_check.contrib.atlassian` | `GitHub`, `Cloudflare`, `Npm`, `PyPI`, `Sentry`, ... and `AtlassianStatusPage` for any Statuspage | `atlassian` |
| `py_health_check.contrib.rss` | `Azure`, `AWS`, `GoogleCloud`, `Heroku`, `Hetzner`, and `Feed` for any status feed | `rss` |
| `py_health_check.contrib.redis` | `Redis` (standalone, Sentinel, Cluster) | `redis` |
| `py_health_check.contrib.kafka` | `Kafka` | `kafka` |
| `py_health_check.contrib.rabbitmq` | `RabbitMQ` | `rabbitmq` |
| `py_health_check.contrib.celery` | `Ping` | `celery` |
| `py_health_check.contrib.psutil` | `CPU`, `Memory`, `Disk`, `Battery`, `Temperature` | `psutil` |

## Write your own check

```python
import dataclasses

import httpx

from py_health_check import HealthCheck
from py_health_check.exceptions import ServiceUnavailable


@dataclasses.dataclass
class Website(HealthCheck):
    url: str

    async def run(self):
        async with httpx.AsyncClient() as client:
            response = await client.get(self.url)
        if response.status_code >= 500:
            raise ServiceUnavailable(f"HTTP {response.status_code}")
```

## Development

```bash
uv run --extra rss --extra redis --extra kafka --extra rabbitmq --extra celery --extra psutil pytest
```

Integration tests for Redis, Kafka, and RabbitMQ start containers with testcontainers
and are skipped when Docker is not available.

## License

MIT. The code comes from django-health-check, with its full git history.
See [LICENSE](LICENSE).
