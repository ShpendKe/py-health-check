"""Celery app for the Celery health check tests."""

from celery import Celery

app = Celery("tests", broker="memory://")
