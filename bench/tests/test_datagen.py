from bench import datagen
from bench.config import BenchConfig


def make(**kw):
    return datagen.make_dataset(BenchConfig(orders=300, products=120, **kw))


def test_dataset_is_deterministic_per_seed():
    assert make(seed=1) == make(seed=1)
    assert make(seed=1) != make(seed=2)


def test_sizes_follow_the_config():
    dataset = make()
    assert len(dataset.orders) == 300
    assert len(dataset.products) == 120
    assert [o["id"] for o in dataset.orders] == list(range(1, 301))


def test_every_order_has_lines_that_match_its_amount_and_product():
    dataset = make()
    by_id = {p["id"]: p for p in dataset.products}
    for order in dataset.orders:
        assert order["lines"]
        total = 0.0
        for line in order["lines"]:
            product = by_id[line["producto_id"]]
            assert line["categoria"] == product["categoria"]
            assert line["cantidad"] >= 1
            total += line["cantidad"] * line["precio_unitario"]
        assert order["monto"] == round(total, 2)


def test_catalog_attributes_vary_by_category():
    dataset = make()
    key_sets = {tuple(sorted(p["attrs"])) for p in dataset.products}
    categories = {p["categoria"] for p in dataset.products}
    assert len(categories) >= 5
    assert len(key_sets) >= 5  # the keys are not the same for every product


def test_expected_aggregate_adds_up_to_the_order_totals():
    dataset = make()
    expected = datagen.expected_aggregate(dataset)
    assert round(sum(expected.values()), 2) == round(sum(o["monto"] for o in dataset.orders), 2)
    assert all(len(mes) == 7 and mes[4] == "-" for (_, mes) in expected)


def test_catalog_query_has_matches_and_ground_truth():
    dataset = make()
    categoria, filters = datagen.pick_catalog_query(dataset)
    assert len(filters) == 2
    assert datagen.expected_catalog_matches(dataset, categoria, filters) >= 1


def test_events_are_deterministic_and_clickstream_like():
    cfg = BenchConfig(events=50)
    first = datagen.make_events(cfg, 50)
    assert first == datagen.make_events(cfg, 50)
    assert len({e["event_id"] for e in first}) == 50
    assert {e["tipo"] for e in first} <= {"view", "add_to_cart", "checkout", "purchase"}
    assert set(first[0]) >= {"event_id", "ts", "session_id", "comprador_hash", "producto_id", "tipo", "canal"}
