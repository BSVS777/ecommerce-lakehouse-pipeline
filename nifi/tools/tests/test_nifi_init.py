"""Unit tests for the flow deployment logic (no NiFi needed: the API is faked)."""
import pytest

import nifi_init
from nifi_init import (
    GROUP_NAME,
    NifiApi,
    build_parameter_context_update,
    deploy,
    parameter_values,
    wait_for_nifi,
)

ENV = {
    "MARKETPLACE_DB_USER": "marketplace",
    "MARKETPLACE_DB_PASSWORD": "pg-secret",
    "MONGO_USER": "mongo",
    "MONGO_PASSWORD": "mongo-secret",
    "MINIO_ROOT_USER": "minio-user",
    "MINIO_ROOT_PASSWORD": "minio-secret",
}


def context_entity(**unset):
    """A parameter context as the NiFi API returns it (sensitive values come back unset)."""
    names = {
        "postgres.url": ("jdbc:postgresql://postgres:5432/marketplace", False),
        "postgres.user": ("marketplace", False),
        "postgres.password": (None, True),
        "minio.access.key": (None, True),
    }
    parameters = []
    for name, (value, sensitive) in names.items():
        if name in unset:
            value = None
        parameters.append({"parameter": {"name": name, "value": value, "sensitive": sensitive}})
    return {
        "id": "ctx-1",
        "revision": {"version": 3},
        "component": {"id": "ctx-1", "name": "ingest-to-raw-params", "parameters": parameters},
    }


def fill_all(entity):
    for entry in entity["component"]["parameters"]:
        entry["parameter"]["value"] = entry["parameter"]["value"] or "x"
    return entity


class FakeApi:
    """Records every call so tests can assert on the order of the deployment steps."""

    def __init__(self, existing_group=None, context=None):
        self.existing_group = existing_group
        self.context = context if context is not None else context_entity()
        self.calls = []

    def find_process_group(self, name):
        self.calls.append(("find", name))
        return self.existing_group

    def upload_process_group(self, flow_file, name):
        self.calls.append(("upload", name))
        return "new-group-id"

    def get_parameter_context(self, group_id):
        self.calls.append(("get_context", group_id))
        return self.context

    def update_parameter_context(self, payload):
        self.calls.append(("update_context", payload))

    def stop_process_group(self, group_id):
        self.calls.append(("stop", group_id))

    def disable_controller_services(self, group_id):
        self.calls.append(("disable_services", group_id))

    def enable_controller_services(self, group_id):
        self.calls.append(("enable_services", group_id))

    def start_process_group(self, group_id):
        self.calls.append(("start", group_id))

    def names(self):
        return [call[0] for call in self.calls]


# --- parameter values from the environment -------------------------------------------


def test_parameter_values_maps_env_to_nifi_parameters():
    values = parameter_values(ENV)
    assert values["postgres.user"] == "marketplace"
    assert values["postgres.password"] == "pg-secret"
    assert values["postgres.url"] == "jdbc:postgresql://postgres:5432/marketplace"
    assert values["mongo.password"] == "mongo-secret"
    assert values["minio.access.key"] == "minio-user"
    assert values["minio.secret.key"] == "minio-secret"
    assert values["minio.endpoint"] == "http://minio:9000"
    assert values["minio.bucket"] == "datalake"
    assert values["kafka.bootstrap"] == "kafka:9092"
    assert values["kafka.topic"] == "clickstream"


def test_least_privilege_credentials_win_over_the_owner_credentials():
    env = {**ENV, "NIFI_DB_USER": "nifi_ingest", "NIFI_DB_PASSWORD": "ingest-secret",
           "NIFI_MONGO_USER": "mongo_lector", "NIFI_MONGO_PASSWORD": "reader-secret"}
    values = parameter_values(env)
    assert values["postgres.user"] == "nifi_ingest"
    assert values["postgres.password"] == "ingest-secret"
    assert values["mongo.user"] == "mongo_lector"
    assert values["mongo.password"] == "reader-secret"


def test_owner_credentials_are_the_fallback_when_no_ingest_role_is_configured():
    values = parameter_values(ENV)
    assert (values["postgres.user"], values["mongo.user"]) == ("marketplace", "mongo")


def test_parameter_values_fails_clearly_when_a_secret_is_missing():
    env = {k: v for k, v in ENV.items() if k != "MINIO_ROOT_PASSWORD"}
    with pytest.raises(KeyError, match="MINIO_ROOT_PASSWORD"):
        parameter_values(env)


def test_parameter_values_env_overrides_connection_defaults():
    values = parameter_values({**ENV, "MINIO_ENDPOINT": "http://other:9000", "KAFKA_BOOTSTRAP": "k:1"})
    assert values["minio.endpoint"] == "http://other:9000"
    assert values["kafka.bootstrap"] == "k:1"


# --- update payload -----------------------------------------------------------------


def test_update_payload_sets_every_known_parameter_and_keeps_revision():
    payload = build_parameter_context_update(context_entity(), parameter_values(ENV))
    assert payload["id"] == "ctx-1"
    assert payload["revision"] == {"version": 3}
    by_name = {p["parameter"]["name"]: p["parameter"] for p in payload["component"]["parameters"]}
    assert by_name["postgres.password"]["value"] == "pg-secret"
    assert by_name["minio.access.key"]["value"] == "minio-user"
    assert by_name["postgres.url"]["value"] == "jdbc:postgresql://postgres:5432/marketplace"


def test_update_payload_keeps_the_sensitive_flag_of_each_parameter():
    payload = build_parameter_context_update(context_entity(), parameter_values(ENV))
    by_name = {p["parameter"]["name"]: p["parameter"] for p in payload["component"]["parameters"]}
    assert by_name["postgres.password"]["sensitive"] is True
    assert by_name["postgres.user"]["sensitive"] is False


def test_update_payload_only_contains_parameters_declared_in_the_context():
    payload = build_parameter_context_update(context_entity(), parameter_values(ENV))
    names = {p["parameter"]["name"] for p in payload["component"]["parameters"]}
    assert names == {"postgres.url", "postgres.user", "postgres.password", "minio.access.key"}


def test_update_payload_fails_when_context_parameter_has_no_value_source():
    entity = context_entity()
    entity["component"]["parameters"].append(
        {"parameter": {"name": "unknown.param", "value": None, "sensitive": False}}
    )
    with pytest.raises(KeyError, match="unknown.param"):
        build_parameter_context_update(entity, parameter_values(ENV))


# --- deploy: idempotency --------------------------------------------------------------


def test_deploy_uploads_sets_parameters_enables_services_then_starts():
    api = FakeApi(existing_group=None)
    result = deploy(api, ENV, "flow.json")
    assert result == "deployed"
    assert api.names() == ["find", "upload", "get_context", "update_context", "enable_services", "start"]
    assert ("upload", GROUP_NAME) in api.calls
    assert ("start", "new-group-id") in api.calls


def test_deploy_skips_upload_when_group_exists_and_parameters_are_set():
    api = FakeApi(existing_group="existing-id", context=fill_all(context_entity()))
    result = deploy(api, ENV, "flow.json")
    assert result == "already-deployed"
    assert "upload" not in api.names()
    assert "update_context" not in api.names()
    assert api.names()[-2:] == ["enable_services", "start"]


def test_deploy_repairs_a_half_deployed_group_missing_secrets():
    api = FakeApi(existing_group="existing-id")
    result = deploy(api, ENV, "flow.json")
    assert result == "already-deployed"
    assert "upload" not in api.names()
    assert "update_context" in api.names()


def test_deploy_reconciles_a_changed_username_on_an_existing_deployment():
    """Switching NiFi to the ingest role on a stack deployed with the owner role."""
    api = FakeApi(existing_group="existing-id", context=fill_all(context_entity()))
    deploy(api, {**ENV, "NIFI_DB_USER": "nifi_ingest", "NIFI_DB_PASSWORD": "ingest-secret"}, "flow.json")
    update = [call for call in api.calls if call[0] == "update_context"]
    assert len(update) == 1
    # NiFi refuses to change a parameter that a running processor or enabled service uses
    assert api.names() == ["find", "get_context", "stop", "disable_services", "update_context", "enable_services", "start"]
    by_name = {p["parameter"]["name"]: p["parameter"]["value"] for p in update[0][1]["component"]["parameters"]}
    assert by_name["postgres.user"] == "nifi_ingest"
    assert by_name["postgres.password"] == "ingest-secret"


def test_deploy_leaves_an_up_to_date_deployment_untouched():
    api = FakeApi(existing_group="existing-id", context=fill_all(context_entity()))
    deploy(api, ENV, "flow.json")
    assert "update_context" not in api.names()


def test_deploy_twice_never_uploads_twice():
    api = FakeApi(existing_group=None)
    deploy(api, ENV, "flow.json")
    api.existing_group = "new-group-id"
    fill_all(api.context)
    deploy(api, ENV, "flow.json")
    assert api.names().count("upload") == 1


# --- waiting for NiFi -----------------------------------------------------------------


def test_wait_for_nifi_polls_until_ready():
    states = iter([False, False, True])
    slept = []
    ticks = iter(range(0, 1000))
    wait_for_nifi(lambda: next(states), timeout=60, interval=5, sleep=slept.append, clock=lambda: next(ticks))
    assert slept == [5, 5]


def test_wait_for_nifi_times_out_with_clear_error():
    ticks = iter(range(0, 10_000, 30))
    with pytest.raises(TimeoutError, match="NiFi"):
        wait_for_nifi(lambda: False, timeout=60, interval=5, sleep=lambda s: None, clock=lambda: next(ticks))


# --- HTTP layer -----------------------------------------------------------------------


class StubResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code, self.text = payload, status, str(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class StubSession:
    def __init__(self, routes):
        self.routes, self.requests = routes, []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return self.routes[(method, url.split("/nifi-api")[1])]


def test_find_process_group_matches_by_exact_name():
    flow = {
        "processGroupFlow": {
            "flow": {
                "processGroups": [
                    {"id": "a", "component": {"name": "other"}},
                    {"id": "b", "component": {"name": GROUP_NAME}},
                ]
            }
        }
    }
    session = StubSession({("GET", "/flow/process-groups/root"): StubResponse(flow)})
    api = NifiApi("http://nifi:8080", session=session)
    assert api.find_process_group(GROUP_NAME) == "b"
    assert api.find_process_group("missing") is None


def test_is_ready_false_on_connection_error():
    class Broken:
        def request(self, *args, **kwargs):
            raise ConnectionError("down")

    assert NifiApi("http://nifi:8080", session=Broken()).is_ready() is False


def test_module_exposes_group_name_used_by_the_flow_export():
    assert nifi_init.GROUP_NAME == "ingest-to-raw"
