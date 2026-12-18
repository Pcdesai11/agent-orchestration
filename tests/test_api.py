from fastapi.testclient import TestClient

from app.api.main import app


def test_health_and_task_round_trip():
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["llm_mode"] == "fake"

        created = client.post("/tasks", json={"objective": "Draft a launch brief for the Northline campus pilot."})
        assert created.status_code == 200
        task_id = created.json()["id"]

        detail = client.get(f"/tasks/{task_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["status"] == "completed"
        assert body["events"]
        agents = {event["agent"] for event in body["events"]}
        assert {"supervisor", "researcher", "analyst", "writer", "reviewer"} <= agents

        memory = client.get("/memory")
        assert memory.status_code == 200
        assert memory.json()


def test_escalation_api_requires_a_decision():
    with TestClient(app) as client:
        created = client.post(
            "/tasks",
            json={"objective": "Email the launch brief to every student and publish it on the public site."},
        )
        task_id = created.json()["id"]
        detail = client.get(f"/tasks/{task_id}").json()
        assert detail["status"] == "awaiting_human"
        open_items = client.get("/escalations").json()
        assert open_items
        escalation_id = open_items[0]["id"]
        resolved = client.post(
            f"/escalations/{escalation_id}/resolve",
            json={"action": "approve", "note": "Approved for the office to send."},
        )
        assert resolved.status_code == 200
        finished = client.get(f"/tasks/{task_id}").json()
        assert finished["status"] == "completed"
