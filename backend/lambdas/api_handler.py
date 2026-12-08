"""Lambda entry point for the FastAPI app (Phase 0/1 hosting option).

Packaging: build with the repo root as the source root so that ``app`` and
``lambdas`` are both importable, e.g. ``pip install -r backend/requirements.txt
-t build/`` then zip ``app/``, ``lambdas/`` and the installed deps.

``lifespan="off"`` is deliberate: the container's SQLite file is ephemeral, so
running ``create_all`` per invocation buys nothing. Database migrations belong
in the deployment pipeline, not the request path.
"""
from __future__ import annotations

from mangum import Mangum

from app.main import app

handler = Mangum(app, lifespan="off")
