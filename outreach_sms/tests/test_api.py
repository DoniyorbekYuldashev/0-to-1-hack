from fastapi.testclient import TestClient

from outreach_sms.api import create_app


def test_contract_endpoints(channel, request_):
    with TestClient(create_app(channel)) as http:
        assert http.post("/estimate", json=request_()).json()["cost_uzs"] == 175
        assert http.post("/check", json=request_()).json() == {"allowed": True, "reason": None}
        sent = http.post("/send", json=request_()).json()
        assert sent["status"] == "sent" and sent["dry_run"] is True
        assert http.get("/status/r1").json() == sent
        assert http.get("/status/none").status_code == 404
        assert http.post("/events", json={"event": "opt_out", "guest_ref": "g9"}).json()["ok"]
        assert http.post("/check", json=request_("r9", "g9")).json()["reason"] == "opted_out"


def test_render(channel):
    with TestClient(create_app(channel)) as http:
        body = {"language": "ru", "restaurant_name": "Rayhon", "offer": {"discount_pct": 10, "dish": "Плов"}}
        rendered = http.post("/render", json=body).json()
        assert "Плов -10%" in rendered["message"] and rendered["segments"] == 1
        assert http.post("/render", json={"language": "en"}).status_code == 400


def test_api_key(make_channel, request_):
    with TestClient(create_app(make_channel(api_key="k"))) as http:
        assert http.post("/send", json=request_()).status_code == 401
        ok = http.post("/send", json=request_(), headers={"Authorization": "Bearer k"})
        assert ok.status_code == 200


def test_callback_secret_and_paths(make_channel):
    opt_out = {"event": "opt_out", "guest_ref": "g1"}
    with TestClient(create_app(make_channel(callback_secret="s3"))) as http:
        assert http.post("/events", json=opt_out).status_code == 403
        assert http.post("/events/status", json=opt_out).status_code == 403
        assert http.post("/events/wrong", json=opt_out).status_code == 403
        for path in ("/events?key=s3", "/events/s3", "/events/s3/status", "/events/status?key=s3"):
            assert http.post(path, json=opt_out).status_code == 200, path


def test_callbacks_as_form_data(channel):
    with TestClient(create_app(channel)) as http:
        response = http.post("/events", data={"request_id": "x", "status": "DELIVRD"})
        assert response.json() == {"ok": True, "updated": 0, "unknown": 1}
        assert http.post("/events", content=b"oops").status_code == 400
