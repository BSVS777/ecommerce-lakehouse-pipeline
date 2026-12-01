"""One-shot NiFi deployment: uploads the exported `ingest-to-raw` flow and starts it.

Idempotent. Re-running it never creates a second copy of the flow:
  * group missing            -> upload the flow, set the parameter values, enable, start
  * group present            -> only fill parameters that still have no value (repair of a
                                half-finished deployment), then make sure it is enabled/running

Connection settings and credentials come from the environment, so the exported
JSON never contains a secret (sensitive parameters are exported without values).
"""
from __future__ import annotations

import os
import sys
import time
from typing import Callable, Mapping

import requests

GROUP_NAME = "ingest-to-raw"

# Non-secret defaults mirror docker-compose.yml (service names on the compose network).
DEFAULTS = {
    "postgres.url": "jdbc:postgresql://postgres:5432/marketplace",
    "mongo.uri": "mongodb://mongo:27017/?authSource=admin",
    "minio.endpoint": "http://minio:9000",
    "minio.bucket": "datalake",
    "kafka.bootstrap": "kafka:9092",
    "kafka.topic": "clickstream",
}
# parameter name -> environment variable that overrides the default (optional)
OPTIONAL_ENV = {
    "postgres.url": "POSTGRES_URL",
    "mongo.uri": "MONGO_URI",
    "minio.endpoint": "MINIO_ENDPOINT",
    "minio.bucket": "LAKE_BUCKET",
    "kafka.bootstrap": "KAFKA_BOOTSTRAP",
    "kafka.topic": "CLICKSTREAM_TOPIC",
}
# parameter name -> environment variable with a least-privilege credential (docs/security.md,
# D-31). When set it wins over the owner credential below, so NiFi runs with the SELECT-only
# PostgreSQL role and the read-only MongoDB user instead of the owners.
PREFERRED_ENV = {
    "postgres.user": "NIFI_DB_USER",
    "postgres.password": "NIFI_DB_PASSWORD",
    "mongo.user": "NIFI_MONGO_USER",
    "mongo.password": "NIFI_MONGO_PASSWORD",
}
# parameter name -> environment variable that must be present (credentials)
REQUIRED_ENV = {
    "postgres.user": "MARKETPLACE_DB_USER",
    "postgres.password": "MARKETPLACE_DB_PASSWORD",
    "mongo.user": "MONGO_USER",
    "mongo.password": "MONGO_PASSWORD",
    "minio.access.key": "MINIO_ROOT_USER",
    "minio.secret.key": "MINIO_ROOT_PASSWORD",
}


def parameter_values(env: Mapping[str, str]) -> dict[str, str]:
    """Value for every parameter of the context, resolved from the environment."""
    values = {name: env.get(var) or DEFAULTS[name] for name, var in OPTIONAL_ENV.items()}
    for name, var in REQUIRED_ENV.items():
        preferred = env.get(PREFERRED_ENV.get(name, ""))
        if not preferred and not env.get(var):
            raise KeyError(f"environment variable {var} is required (parameter {name})")
        values[name] = preferred or env[var]
    return values


def build_parameter_context_update(context: dict, values: Mapping[str, str]) -> dict:
    """Entity for a NiFi parameter-context update request.

    Only parameters declared by the context are sent; a declared parameter with
    no known value is a deployment error rather than something to guess.
    """
    parameters = []
    for entry in context["component"]["parameters"]:
        name = entry["parameter"]["name"]
        if name not in values:
            raise KeyError(f"no value source for parameter {name}")
        sensitive = bool(entry["parameter"].get("sensitive"))
        parameters.append({"parameter": {"name": name, "value": values[name], "sensitive": sensitive}})
    return {
        "id": context["id"],
        "revision": context["revision"],
        "component": {"id": context["id"], "name": context["component"]["name"], "parameters": parameters},
    }


def has_unset_parameters(context: dict) -> bool:
    return any(entry["parameter"].get("value") is None for entry in context["component"]["parameters"])


def has_stale_parameters(context: dict, values: Mapping[str, str]) -> bool:
    """A visible (non-sensitive) parameter whose value differs from the environment, for example
    the database user after switching to the ingest role. Sensitive values cannot be read back
    from NiFi, so a changed password alone is not detected: change the user or redeploy."""
    return any(
        not entry["parameter"].get("sensitive")
        and entry["parameter"]["name"] in values
        and entry["parameter"].get("value") is not None
        and entry["parameter"]["value"] != values[entry["parameter"]["name"]]
        for entry in context["component"]["parameters"]
    )


def wait_for_nifi(
    is_ready: Callable[[], bool],
    timeout: float = 600,
    interval: float = 5,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    started = clock()
    while not is_ready():
        if clock() - started > timeout:
            raise TimeoutError(f"NiFi API not ready after {timeout}s")
        sleep(interval)


def deploy(api, env: Mapping[str, str], flow_file: str, log: Callable[[str], None] = print) -> str:
    """Deploy (or repair) the flow; returns "deployed" or "already-deployed"."""
    values = parameter_values(env)
    group_id = api.find_process_group(GROUP_NAME)
    outcome = "already-deployed"
    if group_id is None:
        log(f"process group '{GROUP_NAME}' not found: uploading {flow_file}")
        group_id = api.upload_process_group(flow_file, GROUP_NAME)
        outcome = "deployed"
    else:
        log(f"process group '{GROUP_NAME}' already exists ({group_id}): not uploading again")

    context = api.get_parameter_context(group_id)
    if outcome == "deployed" or has_unset_parameters(context) or has_stale_parameters(context, values):
        if outcome != "deployed":
            # NiFi rejects a parameter change while a running processor or an enabled
            # controller service references it, so quiesce the group first.
            log("stopping the flow to change parameter values")
            api.stop_process_group(group_id)
            api.disable_controller_services(group_id)
        log("setting parameter context values from the environment")
        api.update_parameter_context(build_parameter_context_update(context, values))

    log("enabling controller services")
    api.enable_controller_services(group_id)
    log("starting processors")
    api.start_process_group(group_id)
    return outcome


class NifiApi:
    """Thin client over the NiFi 1.x REST API (only what the deployment needs)."""

    def __init__(self, base_url: str, session=None, poll_interval: float = 2, timeout: float = 120):
        self.base = base_url.rstrip("/") + "/nifi-api"
        self.session = session or requests.Session()
        self.poll_interval = poll_interval
        self.timeout = timeout

    # -- plumbing --
    def call(self, method: str, path: str, **kwargs):
        response = self.session.request(method, self.base + path, timeout=60, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> HTTP {response.status_code}: {response.text[:500]}")
        return response.json() if response.text else None

    def poll(self, fetch: Callable[[], dict], done: Callable[[dict], bool], what: str) -> dict:
        deadline = time.monotonic() + self.timeout
        while True:
            state = fetch()
            if done(state):
                return state
            if time.monotonic() > deadline:
                raise TimeoutError(f"timed out waiting for {what}")
            time.sleep(self.poll_interval)

    # -- readiness / lookup --
    def is_ready(self) -> bool:
        try:
            self.call("GET", "/flow/process-groups/root")
            return True
        except Exception:
            return False

    def root_id(self) -> str:
        return self.call("GET", "/process-groups/root")["id"]

    def find_process_group(self, name: str):
        flow = self.call("GET", "/flow/process-groups/root")
        for group in flow["processGroupFlow"]["flow"]["processGroups"]:
            if group["component"]["name"] == name:
                return group["id"]
        return None

    # -- deployment steps --
    def upload_process_group(self, flow_file: str, name: str) -> str:
        with open(flow_file, "rb") as handle:
            entity = self.call(
                "POST",
                f"/process-groups/{self.root_id()}/process-groups/upload",
                data={"groupName": name, "positionX": "100", "positionY": "100", "clientId": "nifi-init"},
                files={"file": (os.path.basename(flow_file), handle, "application/json")},
            )
        return entity["id"]

    def get_parameter_context(self, group_id: str) -> dict:
        group = self.call("GET", f"/process-groups/{group_id}")
        context_id = group["component"]["parameterContext"]["id"]
        return self.call("GET", f"/parameter-contexts/{context_id}")

    def update_parameter_context(self, payload: dict) -> None:
        context_id = payload["id"]
        request = self.call("POST", f"/parameter-contexts/{context_id}/update-requests", json=payload)["request"]
        path = f"/parameter-contexts/{context_id}/update-requests/{request['requestId']}"
        state = self.poll(lambda: self.call("GET", path)["request"], lambda r: r["complete"], "parameter update")
        self.call("DELETE", path)
        if state.get("failureReason"):
            raise RuntimeError(f"parameter update failed: {state['failureReason']}")

    def stop_process_group(self, group_id: str) -> None:
        self.call(
            "PUT",
            f"/flow/process-groups/{group_id}",
            json={"id": group_id, "state": "STOPPED", "disconnectedNodeAcknowledged": False},
        )
        self.poll(
            lambda: self.call("GET", f"/process-groups/{group_id}"),
            lambda group: group["runningCount"] == 0,
            "processors to stop",
        )

    def disable_controller_services(self, group_id: str) -> None:
        self.call(
            "PUT",
            f"/flow/process-groups/{group_id}/controller-services",
            json={"id": group_id, "state": "DISABLED", "disconnectedNodeAcknowledged": False},
        )
        self.poll(
            lambda: self.call(
                "GET",
                f"/flow/process-groups/{group_id}/controller-services"
                "?includeAncestorGroups=false&includeDescendantGroups=true",
            )["controllerServices"],
            lambda items: all(s["component"]["state"] == "DISABLED" for s in items),
            "controller services to disable",
        )

    def enable_controller_services(self, group_id: str) -> None:
        self.call(
            "PUT",
            f"/flow/process-groups/{group_id}/controller-services",
            json={"id": group_id, "state": "ENABLED", "disconnectedNodeAcknowledged": False},
        )

        def services():
            listing = self.call(
                "GET",
                f"/flow/process-groups/{group_id}/controller-services"
                "?includeAncestorGroups=false&includeDescendantGroups=true",
            )
            return listing["controllerServices"]

        def all_enabled(items):
            invalid = [s["component"]["name"] for s in items if s["component"]["validationStatus"] == "INVALID"]
            if invalid:
                raise RuntimeError(f"controller services are invalid: {invalid}")
            return all(s["component"]["state"] == "ENABLED" for s in items)

        self.poll(services, all_enabled, "controller services to enable")

    def start_process_group(self, group_id: str) -> None:
        self.call(
            "PUT",
            f"/flow/process-groups/{group_id}",
            json={"id": group_id, "state": "RUNNING", "disconnectedNodeAcknowledged": False},
        )


def main() -> int:
    base_url = os.environ.get("NIFI_URL", "http://nifi:8080")
    flow_file = os.environ.get("FLOW_FILE", "/flows/ingest-to-raw.json")
    api = NifiApi(base_url)
    print(f"waiting for NiFi at {base_url}", flush=True)
    wait_for_nifi(api.is_ready)
    outcome = deploy(api, os.environ, flow_file, log=lambda m: print(m, flush=True))
    print(f"nifi-init finished: {outcome}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
