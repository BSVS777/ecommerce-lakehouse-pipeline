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
