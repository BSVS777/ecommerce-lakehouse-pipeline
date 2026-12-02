import pytest

from bench import names
from bench.config import BenchConfig, Endpoints


def test_defaults_use_the_group_seed():
    cfg = BenchConfig()
    assert cfg.seed == 417230865
    assert cfg.repetitions >= 5 and cfg.warmup >= 1


def test_environment_overrides_sizes_and_seed():
    cfg = BenchConfig.from_env({"BENCH_ORDERS": "500", "BENCH_REPETITIONS": "3", "SEED": "7"})
    assert (cfg.orders, cfg.repetitions, cfg.seed) == (500, 3, 7)


def test_empty_environment_values_keep_the_default():
    assert BenchConfig.from_env({"SEED": "", "BENCH_ORDERS": ""}) == BenchConfig()


def test_tiny_profile_is_small():
    tiny = BenchConfig.tiny()
    assert tiny.orders <= 1000 and tiny.events <= 1000 and tiny.repetitions <= 3


@pytest.mark.parametrize("field", ["orders", "products", "repetitions", "events", "lake_rows"])
def test_non_positive_sizes_are_rejected(field):
    with pytest.raises(ValueError):
        BenchConfig(**{field: 0})


def test_warmup_may_be_zero_but_not_negative():
    BenchConfig(warmup=0)
    with pytest.raises(ValueError):
        BenchConfig(warmup=-1)


def test_endpoints_defaults_and_overrides():
    default = Endpoints.from_env({})
    assert (default.pg_host, default.kafka_bootstrap, default.bucket) == ("postgres", "kafka:9092", "datalake")
    custom = Endpoints.from_env({"PG_HOST": "db", "KAFKA_BOOTSTRAP": "k:1", "MINIO_ROOT_USER": "u"})
    assert (custom.pg_host, custom.kafka_bootstrap, custom.minio_user) == ("db", "k:1", "u")


def test_benchmark_names_are_isolated_from_production():
    assert names.PG_DATABASE == "bench" and names.MONGO_DATABASE == "bench"
    assert names.KAFKA_TOPIC == "bench-events" and names.LAKE_PREFIX == "bench/"


@pytest.mark.parametrize("kind,value", [("database", "marketplace"), ("database", "dw"), ("topic", "clickstream"),
                                        ("prefix", "raw/"), ("prefix", "curated/")])
def test_production_names_are_refused(kind, value):
    with pytest.raises(ValueError):
        names.ensure_bench_name(kind, value)


@pytest.mark.parametrize("kind,value", [("database", "bench"), ("topic", "bench-events"), ("prefix", "bench/x/")])
def test_bench_names_are_accepted(kind, value):
    assert names.ensure_bench_name(kind, value) == value
