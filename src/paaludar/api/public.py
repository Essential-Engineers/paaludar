"""The only app exposed through the tunnel: Exotel's call stream and status callback.
The full API (orders, payouts, dashboard) stays on localhost.

  uv run uvicorn paaludar.api.public:app --port 8101
"""

import logging

from fastapi import FastAPI

from .main import exotel_status, exotel_stream

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

app = FastAPI(title="Paaludar telephony", docs_url=None, redoc_url=None, openapi_url=None)
app.add_api_route("/exotel/status", exotel_status, methods=["POST"])
app.add_api_websocket_route("/exotel/stream", exotel_stream)
