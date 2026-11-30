from datetime import date

from config import GROUP_SEED, STUDENT_IDS, Config, rng_for


def test_group_seed_is_sum_of_student_ids():
    assert STUDENT_IDS == (208540405, 208690460)
    assert GROUP_SEED == sum(STUDENT_IDS) == 417230865


def test_default_config_uses_group_seed_and_fixed_reference_date():
    cfg = Config()
    assert cfg.seed == 417230865
    assert cfg.reference_date == date(2026, 11, 30)
    assert cfg.window_days == 90


def test_from_env_overrides_values_with_correct_types():
    cfg = Config.from_env({"SEED": "42", "N_PEDIDOS": "10", "REFERENCE_DATE": "2026-01-15"})
    assert cfg.seed == 42
    assert cfg.n_pedidos == 10
    assert cfg.reference_date == date(2026, 1, 15)
    assert cfg.n_productos == Config().n_productos


def test_from_env_without_overrides_equals_defaults():
    assert Config.from_env({}) == Config()


def test_rng_for_is_reproducible_and_independent_per_stream():
    cfg = Config()
    first = [rng_for(cfg, "productos").random() for _ in range(3)]
    again = [rng_for(cfg, "productos").random() for _ in range(3)]
    other = [rng_for(cfg, "pedidos").random() for _ in range(3)]
    assert first == again
    assert first != other
