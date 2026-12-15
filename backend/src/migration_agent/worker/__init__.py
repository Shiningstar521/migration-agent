"""Celery worker package: broker app, runtime, tasks and dispatcher.

Importing modules in this package must not connect to Redis or PostgreSQL;
the Celery app is built lazily and connections open on first publish or when
the worker process starts.
"""
