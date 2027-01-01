from fastapi.testclient import TestClient

from hermes_mission_control.app import create_app
from hermes_mission_control.knowledge import KnowledgeStore


def test_private_atlas_local_only_and_revision_pinned(settings, tmp_path):
    class Client:
        async def close(self):
            pass

        async def knowledge_atlas(self, params):
            assert params == {"kind": "claim"}
            return {"scope": "canonical", "nodes": []}

    store = KnowledgeStore(tmp_path / "test.sqlite", (tmp_path,))
    store.initialize()
    path = tmp_path / "internal.md"
    path.write_text("# Archive\n\n[[Momentum]] and [[Liquidity]]")
    store.ingest(str(path))
    url = "/api/knowledge/atlas"
    with TestClient(
        create_app(settings, control_plane=Client(), knowledge=store)
    ) as browser:
        result = browser.get(url, params={"scope": "private"})
        assert result.headers["cache-control"] == "no-store"
        data = result.json()
        assert data["scope"] == "private" and data["bridges"]
        assert all(n["local_only"] for n in data["nodes"])
        local = browser.get(
            url,
            params={"scope": "private", "q": "Liquidity", "revision": data["revision"]},
        ).json()
        assert len(local["nodes"]) == 1
        assert browser.get(
            url, params={"scope": "private", "revision": "a" * 64}
        ).status_code in (409, 422)
        assert (
            browser.get(
                url, params={"scope": "canonical", "kind": "private_source"}
            ).status_code
            == 422
        )
        assert (
            browser.get(
                url,
                params={
                    "scope": "canonical",
                    "after": data["nodes"][0]["id"],
                    "kind": "claim",
                    "revision": data["revision"],
                },
            ).status_code
            == 422
        )
        assert (
            browser.get(url, params={"scope": "canonical", "kind": "claim"}).json()[
                "scope"
            ]
            == "canonical"
        )
        assert browser.get(url).status_code == 422
