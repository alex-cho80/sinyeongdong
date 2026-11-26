def test_health_returns_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_health_reports_db(client):
    r = client.get("/api/health/db")
    assert r.status_code == 200
    assert r.json() == {"db": "ok", "postgis": True}
