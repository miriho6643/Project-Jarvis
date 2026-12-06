import asyncio
import json

import requests
import websockets
from websockets.exceptions import InvalidStatus


BASE_HTTP = "http://127.0.0.1:8000"
BASE_WS = "ws://127.0.0.1:8000"
TOKEN = "smoke-dashboard"
STATION_TOKEN = "smoke-station"


def test_dashboard_routes():
    health = requests.get(f"{BASE_HTTP}/api/health", timeout=5)
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    status = requests.get(f"{BASE_HTTP}/api/status", params={"token": TOKEN}, timeout=5)
    assert status.status_code == 200
    assert status.json()["status"] == "ok"

    stations = requests.get(f"{BASE_HTTP}/api/stations", params={"token": TOKEN}, timeout=5)
    assert stations.status_code == 200

    skills = requests.get(f"{BASE_HTTP}/api/skills", params={"token": TOKEN}, timeout=5)
    assert skills.status_code == 200
    assert len(skills.json()["skills"]) >= 8

    plan = requests.post(
        f"{BASE_HTTP}/api/tasks/plan",
        params={"token": TOKEN},
        json={"request": "check the system and search the web", "station_id": "livingroom"},
        timeout=5,
    )
    assert plan.status_code == 200
    assert plan.json()["steps"]


def test_station_registration():
    async def connect():
        url = f"{BASE_WS}/ws/stations/livingroom?token={STATION_TOKEN}"
        async with websockets.connect(url) as websocket:
            await websocket.send(json.dumps({
                "protocol": 1,
                "type": "station.register",
                "payload": {"room": "Living Room", "transport": "websocket"},
            }))
            response = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
            assert response["type"] == "station.registered"

    asyncio.run(connect())


def test_station_rejects_invalid_token():
    async def connect():
        url = f"{BASE_WS}/ws/stations/livingroom?token=invalid-token"
        try:
            async with websockets.connect(url):
                raise AssertionError("invalid station token was accepted")
        except InvalidStatus:
            return

    asyncio.run(connect())
