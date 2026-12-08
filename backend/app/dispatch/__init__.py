"""Phase 3 dispatch: job creation, offer cascade and mechanic acceptance.

The module is deliberately AWS-shape-agnostic. ``store.py`` ships an in-memory
implementation (used by tests and local development) and a DynamoDB one; the
cascade never talks to a database or a queue directly.
"""
from app.dispatch.cascade import CascadeConfig, DispatchService
from app.dispatch.store import create_store, reset_store

__all__ = ["CascadeConfig", "DispatchService", "create_store", "reset_store"]
