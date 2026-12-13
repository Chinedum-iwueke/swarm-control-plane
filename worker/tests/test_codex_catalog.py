import runpy
from pathlib import Path

import pytest


models = runpy.run_path(str(Path(__file__).parents[1] / "scripts/refresh_codex_catalog.py"))["models"]


def test_catalog_collects_new_models_and_preserves_hidden_status():
    def request(method, params):
        if method == "initialize":
            return {}
        if params["cursor"] is None:
            return {"data": [{"id": "old", "hidden": True}], "nextCursor": "second"}
        assert params["cursor"] == "second"
        return {"data": [{"id": "new", "isDefault": True}]}

    result = models(request)
    assert result["old"]["hidden"]
    assert result["new"]["default"]


@pytest.mark.parametrize("page", [
    {"data": []},
    {"data": [{"id": ""}]},
    {"data": [{"id": "truncated"}], "nextCursor": "loop"},
])
def test_invalid_catalog_cannot_replace_inventory(page):
    with pytest.raises(ValueError):
        models(lambda method, params: page)
