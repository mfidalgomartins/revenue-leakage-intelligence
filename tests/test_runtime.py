from src.runtime import configure_runtime


def test_configure_runtime_sets_mplconfigdir_when_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("MPLCONFIGDIR", raising=False)

    configure_runtime(tmp_path)

    assert (tmp_path / ".cache" / "matplotlib").is_dir()


def test_configure_runtime_preserves_existing_mplconfigdir(monkeypatch, tmp_path):
    custom = tmp_path / "custom-mpl"
    monkeypatch.setenv("MPLCONFIGDIR", str(custom))

    configure_runtime(tmp_path)

    assert custom.name == "custom-mpl"
