"""Lyzr Agent Studio: the agents behind order intake and the photo check against the sample.

REST calls as documented at docs.lyzr.ai and as the lyzr-adk package (0.1.12) makes them:
POST /v3/agents/ creates, GET /v3/agents/ lists (a JSON list, ids under "_id"), PUT /v3/agents/{id}
updates, POST /v3/inference/chat/ answers with {"response": "<text>"}. A json_schema response_format
on the agent makes that text a JSON object. Images: POST /v3/assets/upload (multipart, field "files",
as Studio's own page sends it) returns {"results": [{"success", "asset_id", "type", "url"}]}, and the
chat takes "assets": [asset_id, ...]. The url is a presigned storage link and is never kept. Uploaded
files stay in Lyzr's storage. Needs LYZR_API_KEY in .env; agents are created once by
scripts/lyzr_agents.py, never at startup.
"""

import json
import uuid
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import httpx

from .db import settings

BASE = "https://agent-prod.studio.lyzr.ai"


class LyzrError(RuntimeError):
    pass


@dataclass(frozen=True)
class AgentSpec:
    name: str
    description: str
    role: str
    goal: str
    instructions: str
    schema_name: str
    schema: dict = field(hash=False)
    model: str = "gpt-4o-mini"

    def body(self) -> dict:
        return {
            "name": self.name, "description": self.description, "agent_role": self.role, "agent_goal": self.goal,
            "agent_instructions": self.instructions, "provider_id": "OpenAI", "model": self.model,
            "llm_credential_id": "lyzr_openai", "temperature": 0, "top_p": 1, "features": [], "tools": [],
            "managed_agents": [], "store_messages": False,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": self.schema_name, "strict": True, "schema": self.schema}},
        }


class Lyzr:
    def __init__(self, key: str, base: str = BASE, timeout: float = 60):
        self._http = httpx.Client(base_url=base, headers={"x-api-key": key, "accept": "application/json"},
                                  timeout=timeout)

    def _call(self, method: str, path: str, **kw):
        try:
            r = self._http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise LyzrError(f"lyzr {path}: {type(e).__name__}") from None
        if r.status_code != 200:
            raise LyzrError(f"lyzr {path}: HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    def agents(self) -> list[dict]:
        out = self._call("GET", "/v3/agents/")
        return out if isinstance(out, list) else out.get("agents", [])

    def create(self, spec: AgentSpec) -> str:
        return self._call("POST", "/v3/agents/", json=spec.body())["agent_id"]

    def update(self, agent_id: str, spec: AgentSpec) -> None:
        self._call("PUT", f"/v3/agents/{agent_id}", json=spec.body())

    def upload_image(self, path: Path) -> str:
        suffix = path.suffix.lower().lstrip(".")
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(suffix)
        if mime is None:
            raise LyzrError(f"not an image Lyzr is sent: {path.name}")
        with path.open("rb") as f:
            out = self._call("POST", "/v3/assets/upload", files={"files": (path.name, f, mime)})
        res = (out.get("results") or [None])[0] if isinstance(out, dict) else None
        if not res or not res.get("success") or not res.get("asset_id") or res.get("type") != "image":
            raise LyzrError("lyzr did not accept the image")
        return res["asset_id"]

    def ask(self, agent_id: str, message: str, assets: list[str] | None = None) -> dict:
        """One stateless turn (a fresh session each time); the agent's schema makes the answer a JSON object."""
        body = {"user_id": "paaludar", "agent_id": agent_id, "session_id": f"{agent_id}-{uuid.uuid4().hex[:10]}",
                "message": message}
        if assets:
            body["assets"] = assets
        out = self._call("POST", "/v3/inference/chat/", json=body)
        try:
            data = json.loads(out["response"])
        except (KeyError, TypeError, ValueError):
            raise LyzrError("lyzr answer was not the JSON its schema asks for") from None
        if not isinstance(data, dict):
            raise LyzrError("lyzr answer was not a JSON object")
        return data


@cache
def client() -> Lyzr:
    if not settings.lyzr_api_key:
        raise LyzrError("LYZR_API_KEY is not set in .env")
    return Lyzr(settings.lyzr_api_key)
