"""Provisioning logic against an in-memory Metabase: idempotent, matches by name, updates in place."""
import copy

import pytest

from metabase import definitions, provision
from metabase.tests.fakes import ApiError, FakeMetabase

ENV = {
    "MB_URL": "http://metabase:3000",
    "MB_ADMIN_EMAIL": "admin@marketplace.local",
    "MB_ADMIN_PASSWORD": "Marketplace2026!",
    "DW_HOST": "postgres",
    "BI_DB_USER": "bi_lector",
    "BI_DB_PASSWORD": "bi_lector_dev",
}


@pytest.fixture()
def config():
    return provision.Config.from_env(ENV)


@pytest.fixture()
def defs():
    return definitions.load()


def snapshot(fake):
    return {
        "databases": sorted(fake.databases),
        "collections": sorted(fake.collections),
        "cards": {card["name"]: card["id"] for card in fake.cards.values()},
        "dashboards": sorted(fake.dashboards),
        "dashcards": sorted(dc["id"] for d in fake.dashboards.values() for dc in d["dashcards"]),
    }


def test_config_uses_defaults_and_the_read_only_role():
    config = provision.Config.from_env({"BI_DB_PASSWORD": "x"})
    assert config.url == "http://metabase:3000"
    assert config.bi_user == "bi_lector"
    assert config.dw_name == "dw" and config.dw_port == 5432
    assert config.admin_email.endswith("@marketplace.local")


def test_first_run_creates_everything(config, defs):
    fake = FakeMetabase()
    summary = provision.run(fake, config, defs, log=lambda message: None)
    assert fake.set_up and fake.session
    assert len(fake.databases) == 1 and len(fake.collections) == 1 and len(fake.dashboards) == 1
    assert len(fake.cards) == len(defs.cards)
    assert fake.sync_calls == [summary["database_id"]]
    assert summary["dashboard_id"] in fake.dashboards


def test_database_is_registered_as_the_read_only_role(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    (database,) = fake.databases.values()
    assert database["engine"] == "postgres"
    assert database["details"]["user"] == "bi_lector"
    assert database["details"]["password"] == "bi_lector_dev"
    assert database["details"]["dbname"] == "dw"


def test_second_run_changes_nothing(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    first = snapshot(fake)
    provision.run(fake, config, defs, log=lambda message: None)
    assert snapshot(fake) == first


def test_second_run_logs_in_instead_of_setting_up_again(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    fake.calls.clear()
    provision.run(fake, config, defs, log=lambda message: None)
    assert ("POST", "/api/setup") not in fake.calls
    assert ("POST", "/api/session") in fake.calls


def test_wrong_admin_password_on_an_existing_instance_fails_loudly(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    wrong = provision.Config.from_env({**ENV, "MB_ADMIN_PASSWORD": "another-password-1"})
    with pytest.raises(ApiError):
        provision.run(fake, wrong, defs, log=lambda message: None)


def test_edited_sql_updates_the_card_in_place(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    before = snapshot(fake)
    edited = copy.deepcopy(defs)
    key = next(iter(edited.cards))
    edited.cards[key]["sql"] = edited.cards[key]["sql"] + "\n-- edited"
    provision.run(fake, config, edited, log=lambda message: None)
    assert snapshot(fake) == before
    card = next(c for c in fake.cards.values() if c["name"] == edited.cards[key]["name"])
    assert card["dataset_query"]["native"]["query"].endswith("-- edited")


def test_a_manually_removed_card_is_recreated_without_touching_the_others(config, defs):
    fake = FakeMetabase()
    provision.run(fake, config, defs, log=lambda message: None)
    before = snapshot(fake)
    removed = next(c for c in fake.cards.values() if c["name"] == defs.cards["embudo"]["name"])
    del fake.cards[removed["id"]]
    provision.run(fake, config, defs, log=lambda message: None)
    after = snapshot(fake)
    assert set(after["cards"]) == set(before["cards"])
    unchanged = {n: i for n, i in before["cards"].items() if n != removed["name"]}
    assert all(after["cards"][n] == i for n, i in unchanged.items())


def test_cards_are_native_sql_on_the_registered_database(config, defs):
    fake = FakeMetabase()
    summary = provision.run(fake, config, defs, log=lambda message: None)
    for card in fake.cards.values():
        assert card["dataset_query"]["type"] == "native"
        assert card["dataset_query"]["database"] == summary["database_id"]
        assert card["collection_id"] == summary["collection_id"]


def test_dashboard_filters_are_wired_to_the_cards(config, defs):
    fake = FakeMetabase()
    summary = provision.run(fake, config, defs, log=lambda message: None)
    dashboard = fake.dashboards[summary["dashboard_id"]]
    assert len(dashboard["parameters"]) >= 2
    wired = {m["parameter_id"] for dc in dashboard["dashcards"] for m in dc.get("parameter_mappings", [])}
    assert {p["id"] for p in dashboard["parameters"]} <= wired
    card_dashcards = [dc for dc in dashboard["dashcards"] if dc["card_id"]]
    assert len(card_dashcards) >= 5
    for dashcard in card_dashcards:
        for mapping in dashcard["parameter_mappings"]:
            assert mapping["card_id"] == dashcard["card_id"]
            assert mapping["target"][0] == "variable"


def test_filter_dropdowns_read_their_values_from_a_card(config, defs):
    fake = FakeMetabase()
    summary = provision.run(fake, config, defs, log=lambda message: None)
    for parameter in fake.dashboards[summary["dashboard_id"]]["parameters"]:
        assert parameter["values_source_type"] == "card"
        assert parameter["values_source_config"]["card_id"] in fake.cards
