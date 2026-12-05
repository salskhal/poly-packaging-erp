"""Minimal Ollama reachability probe (host-installed Ollama; never exposed).
The agent workflow itself is M4 scope."""

from __future__ import annotations

import json
import urllib.request


def probe(base_url: str, model: str, timeout: float = 1.5) -> dict[str, object]:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=timeout) as r:
            names = [m.get("name") for m in json.load(r).get("models", [])]
        return {"reachable": True, "model": model, "model_installed": model in names}
    except Exception:  # noqa: BLE001 - informational only
        return {"reachable": False, "model": model, "model_installed": None}
