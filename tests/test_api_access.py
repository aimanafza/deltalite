import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("ACCESS_CODES", "code-one-aaaa,code-two-bbbb")
    monkeypatch.setenv("MAX_RUNS", "2")
    import app as app_module
    importlib.reload(app_module)
    from delta_lite import presets
    monkeypatch.setattr(presets, "PRESETS", [{"id": "wise", "brand": "Wise", "url": "https://wise.com/help/", "blurb": "x"}])
    monkeypatch.setattr(app_module, "PRESETS", presets.PRESETS)
    submitted = []

    class StubWorker:
        def submit(self, audit_id):
            submitted.append(audit_id)

        def queue_position(self, audit_id):
            return None

    app_module._worker = StubWorker()
    return TestClient(app_module.app), submitted


def test_access_lists_sites_and_runs_left_but_never_codes(api):
    client, _ = api
    r = client.get("/api/access").json()
    assert r["runs_left"] == 2 and r["sites"][0]["id"] == "wise"
    assert "code-one" not in str(r)


def test_only_listed_sites_and_valid_unused_codes_start_runs(api):
    client, submitted = api
    assert client.post("/api/audits", json={"site": "example", "code": "code-one-aaaa"}).status_code == 400
    assert client.post("/api/audits", json={"site": "wise", "code": "nope"}).status_code == 403
    ok = client.post("/api/audits", json={"site": "wise", "code": "code-one-aaaa"})
    assert ok.status_code == 202 and submitted == [ok.json()["id"]]
    again = client.post("/api/audits", json={"site": "wise", "code": "code-one-aaaa"})
    assert again.status_code == 403 and "already been used" in again.json()["detail"]
    assert client.post("/api/audits", json={"site": "wise", "code": "code-two-bbbb"}).status_code == 202
    assert client.get("/api/access").json()["runs_left"] == 0


def test_url_from_the_client_is_ignored(api):
    client, _ = api
    r = client.post("/api/audits", json={"site": "wise", "code": "code-one-aaaa", "url": "https://evil.example"})
    assert r.status_code == 202
    assert client.get(f"/api/audits/{r.json()['id']}/status").json()["url"] == "https://wise.com/help/"
