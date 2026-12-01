"""In-memory stand-in for the parts of the Metabase REST API that `metabase.provision` uses.

It keeps the same observable rules as the real server for what the tests care about: a
second `POST /api/setup` is refused, and every created object gets a new id, so a
provisioning run that creates instead of updating shows up as new ids.
"""
from __future__ import annotations

import copy
import itertools
import re


class ApiError(Exception):
    def __init__(self, status, message=""):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class FakeMetabase:
    def __init__(self):
        self.session = None
        self.set_up = False
        self.users = {}
        self.databases = {}
        self.collections = {}
        self.cards = {}
        self.dashboards = {}
        self.sync_calls = []
        self.calls = []
        self._ids = itertools.count(1)
        self._dashcard_ids = itertools.count(100)

    # --- the interface used by provision.py -------------------------------------------------
    def get(self, path, **params):
        return self._route("GET", path, None)

    def post(self, path, json=None):
        return self._route("POST", path, json)

    def put(self, path, json=None):
        return self._route("PUT", path, json)

    # --- routing ------------------------------------------------------------------------------
    def _route(self, method, path, body):
        self.calls.append((method, path))
        body = copy.deepcopy(body)
        if (method, path) == ("GET", "/api/session/properties"):
            # like v0.50: the setup token stays in the properties after setup, `has-user-setup` tells
            return {"setup-token": "setup-token-1", "has-user-setup": self.set_up, "version": {"tag": "v0.50.26"}}
        if (method, path) == ("POST", "/api/setup"):
            if self.set_up:
                raise ApiError(403, "The /api/setup route can only be used to create the first user")
            self.set_up = True
            self.users[body["user"]["email"]] = body["user"]["password"]
            return {"id": "session-setup"}
        if (method, path) == ("POST", "/api/session"):
            if self.users.get(body["username"]) != body["password"]:
                raise ApiError(401, "Password did not match stored password.")
            return {"id": "session-login"}
        if not self.session:
            raise ApiError(401, "Unauthenticated")

        if path == "/api/database":
            if method == "GET":
                return {"data": list(copy.deepcopy(self.databases).values())}
            return self._create(self.databases, body)
        if m := re.fullmatch(r"/api/database/(\d+)/sync_schema", path):
            self.sync_calls.append(int(m.group(1)))
            return {"status": "ok"}
        if m := re.fullmatch(r"/api/database/(\d+)", path):
            return self._item(self.databases, int(m.group(1)), method, body)
        if path == "/api/collection":
            if method == "GET":
                return list(copy.deepcopy(self.collections).values())
            return self._create(self.collections, body)
        if path == "/api/card":
            if method == "GET":
                return list(copy.deepcopy(self.cards).values())
            return self._create(self.cards, body)
        if m := re.fullmatch(r"/api/card/(\d+)", path):
            return self._item(self.cards, int(m.group(1)), method, body)
        if path == "/api/dashboard":
            if method == "GET":
                return list(copy.deepcopy(self.dashboards).values())
            return self._create(self.dashboards, {**body, "dashcards": []})
        if m := re.fullmatch(r"/api/dashboard/(\d+)", path):
            dashboard_id = int(m.group(1))
            if method == "PUT" and "dashcards" in body:
                body["dashcards"] = self._assign_dashcard_ids(self.dashboards[dashboard_id], body["dashcards"])
            return self._item(self.dashboards, dashboard_id, method, body)
        raise ApiError(404, f"{method} {path}")

    def _create(self, store, body):
        item = {**body, "id": next(self._ids)}
        store[item["id"]] = item
        return copy.deepcopy(item)

    def _item(self, store, item_id, method, body):
        if item_id not in store:
            raise ApiError(404, str(item_id))
        if method == "PUT":
            store[item_id].update(body)
        return copy.deepcopy(store[item_id])

    def _assign_dashcard_ids(self, dashboard, dashcards):
        """Like Metabase: a negative id creates a dashcard, an existing id keeps it, a missing one is deleted."""
        known = {dc["id"] for dc in dashboard["dashcards"]}
        for dashcard in dashcards:
            if dashcard["id"] >= 0 and dashcard["id"] not in known:
                raise ApiError(404, f"dashcard {dashcard['id']}")
            if dashcard["id"] < 0:
                dashcard["id"] = next(self._dashcard_ids)
        return dashcards
