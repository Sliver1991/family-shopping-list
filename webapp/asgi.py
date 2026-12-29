"""Standard ASGI entrypoint configured via environment variables."""

from __future__ import annotations

import os

from webapp.server import create_app

app = create_app(
    data_dir=os.environ.get("DATA_DIR") or None,
    access_token=os.environ.get("ACCESS_TOKEN") or None,
)
