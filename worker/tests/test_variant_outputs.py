def test_native_progress_counts_only_primary_grid_outputs(tmp_path):
    from swarm_worker.executors.alpha_research import variant_outputs

    assert variant_outputs(tmp_path, 4) == {}
    runs = tmp_path / "native-run/experiment/runs"
    runs.mkdir(parents=True)
    assert variant_outputs(tmp_path, 4) == {"variant_outputs": 0}
    for name in ("row_0001", "row_0001_determinism", "row_0002", "row_0005"):
        row = runs / name
        row.mkdir()
        (row / "performance.json").write_text("" if name == "row_0002" else "{}")
    assert variant_outputs(tmp_path, 4) == {"variant_outputs": 1}
    (runs / "row_0003").symlink_to(runs / "row_0001")
    assert variant_outputs(tmp_path, 4) == {}
