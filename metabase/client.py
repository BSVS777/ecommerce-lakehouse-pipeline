"""Minimal Metabase REST client: a session header, JSON in and out, errors that say what failed."""
from __future__ import annotations

import time

import requests


class MetabaseError(Exception):
    """An HTTP error answered by Metabase (status and body are kept for the message)."""

    def __init__(self, method: str, path: str, status: int, body: str):
        super().__init__(f"{method} {path} -> HTTP {status}: {body[:500]}")
        self.status = status


class MetabaseClient:
    def __init__(self, url: str, timeout: float = 60.0):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.session: str | None = None

    def request(self, method: str, path: str, json=None, params=None):
        headers = {"X-Metabase-Session": self.session} if self.session else {}
        response = requests.request(method, f"{self.url}{path}", json=json, params=params,
                                    headers=headers, timeout=self.timeout)
        if response.status_code >= 400:
            raise MetabaseError(method, path, response.status_code, response.text)
        return response.json() if response.content else None

    def get(self, path: str, **params):
        return self.request("GET", path, params=params or None)

    def post(self, path: str, json=None):
        return self.request("POST", path, json=json)

    def put(self, path: str, json=None):
        return self.request("PUT", path, json=json)

    def wait_until_healthy(self, timeout: float = 300.0, interval: float = 3.0) -> None:
        """Block until `/api/health` answers ok (Metabase needs about a minute to start)."""
        deadline = time.monotonic() + timeout
        last = "no answer"
        while time.monotonic() < deadline:
            try:
                if self.get("/api/health").get("status") == "ok":
                    return
                last = "not ok yet"
            except (requests.RequestException, MetabaseError) as error:
                last = str(error)
            time.sleep(interval)
        raise TimeoutError(f"Metabase at {self.url} is not healthy after {timeout:.0f} s ({last})")
