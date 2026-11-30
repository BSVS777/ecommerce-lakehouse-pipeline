import os

from dataset import build_all
from run_generators import write_csv_files


def test_csv_files_are_written_with_one_line_per_record(tmp_path, small_config):
    data = build_all(small_config)
    counts = write_csv_files(data, tmp_path)
    assert counts == {"envios": len(data["envios"]), "mensajerias": len(data["mensajerias"])}
    for name, count in counts.items():
        lines = (tmp_path / f"{name}.csv").read_text(encoding="utf-8").splitlines()
        assert len(lines) == count + 1  # header + records


def test_rewriting_csv_files_is_idempotent(tmp_path, small_config):
    data = build_all(small_config)
    write_csv_files(data, tmp_path)
    first = (tmp_path / "envios.csv").read_bytes()
    write_csv_files(data, tmp_path)
    assert (tmp_path / "envios.csv").read_bytes() == first


def test_unchanged_csv_files_keep_their_modification_time(tmp_path, small_config):
    """Downstream listers (NiFi ListFile) re-ingest a file when its mtime changes."""
    data = build_all(small_config)
    write_csv_files(data, tmp_path)
    target = tmp_path / "envios.csv"
    os.utime(target, (1_000_000_000, 1_000_000_000))
    write_csv_files(data, tmp_path)
    assert target.stat().st_mtime == 1_000_000_000


def test_changed_csv_files_are_rewritten(tmp_path, small_config):
    data = build_all(small_config)
    write_csv_files(data, tmp_path)
    target = tmp_path / "envios.csv"
    os.utime(target, (1_000_000_000, 1_000_000_000))
    data["envios"] = data["envios"][:-1]
    write_csv_files(data, tmp_path)
    assert target.stat().st_mtime > 1_000_000_000
