import asyncio
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import websockets

from core.event_bus import EventBus
from core.conversation_summary import (
    MAX_SUMMARY_CHARS,
    build_summary_messages,
    clean_summary,
    history_with_summary,
)
from core.permissions import PermissionLevel, PermissionManager
from core.piper_voice_source import piper_voice_source, resolve_piper_voice_link
from core.planner import TaskPlanner
from core.session_manager import SessionManager
from integrations.pc_control import open_application
from memory.sqlite_memory import SQLiteMemory
from skills.builtins import register_builtin_skills
from skills.plugin_loader import SkillPluginLoader
from skills.skill_registry import Skill, SkillRegistry
from stations.station_registry import StationRegistry
import station_client
import install_assets

os.environ["JARVIS_DASHBOARD_TOKEN"] = "unit-dashboard"
os.environ["JARVIS_STATION_TOKEN"] = "unit-station"
os.environ["STATION_TOKENS"] = json.dumps({"livingroom": "unit-station"})
from fastapi.testclient import TestClient
import server


def test_task_planner_returns_known_and_fallback_steps():
    planner = TaskPlanner()
    plan = planner.plan("Please search the web", "livingroom")
    assert plan["task_id"]
    assert plan["station_id"] == "livingroom"
    assert plan["steps"][0]["skill"] == "web_search"

    fallback = planner.plan("", "livingroom")
    assert fallback["steps"][0]["skill"] == "conversation"


def test_piper_voice_can_be_selected_with_a_hugging_face_link():
    repo_source = resolve_piper_voice_link(
        "https://huggingface.co/example/piper-de_voice"
    )
    assert repo_source.model_url == (
        "https://huggingface.co/example/piper-de_voice/resolve/main/model.onnx"
    )
    assert repo_source.config_url == (
        "https://huggingface.co/example/piper-de_voice/resolve/main/config.json"
    )
    assert repo_source.filename == "piper-de_voice.onnx"

    file_source = resolve_piper_voice_link(
        "https://huggingface.co/example/piper-voices/blob/main/de/voice.onnx?download=true"
    )
    assert file_source.model_url == (
        "https://huggingface.co/example/piper-voices/resolve/main/de/voice.onnx?download=true"
    )
    assert file_source.config_url == (
        "https://huggingface.co/example/piper-voices/resolve/main/de/voice.onnx.json?download=true"
    )

    custom_source = piper_voice_source(
        "de",
        {"piper_path": "de/de_DE/thorsten/medium/old.onnx"},
        {
            "PIPER_VOICE_URL_DE": "https://huggingface.co/example/voice",
            "PIPER_VOICE_CONFIG_URL_DE": "https://cdn.example/voice-config.json",
        },
    )
    assert custom_source.config_url == "https://cdn.example/voice-config.json"
    with pytest.raises(ValueError):
        resolve_piper_voice_link("not-a-url")


def test_conversation_summary_is_bounded_and_rejects_empty_response_text():
    history = [
        {"role": "user", "content": "I prefer short answers."},
        {"role": "assistant", "content": "Understood."},
    ]
    messages = build_summary_messages(history, "User speaks German.", "de")
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    source = json.loads(messages[1]["content"])
    assert source["previous_summary"] == "User speaks German."
    assert source["archived_messages"] == history

    assert clean_summary(
        "Da Sie keinen Text zum Zusammenfassen bereitgestellt haben. Bitte fügen Sie Text hinzu."
    ) == ""
    assert len(clean_summary("word " * (MAX_SUMMARY_CHARS + 10))) <= MAX_SUMMARY_CHARS
    assert build_summary_messages([{"role": "tool", "content": "ignored"}], "", "de") == []


def test_summary_context_is_used_without_mutating_saved_history():
    history = [
        {"role": "system", "content": "Base instructions"},
        {"role": "user", "content": "Latest question"},
    ]
    model_history = history_with_summary(history, "User prefers concise answers.")
    assert model_history[1]["role"] == "system"
    assert "User prefers concise answers." in model_history[1]["content"]
    assert model_history[-1] == history[-1]
    assert len(history) == 2


def test_permission_manager_accepts_enum_and_string_but_rejects_invalid():
    manager = PermissionManager()
    assert manager.is_authorized("get_time", PermissionLevel.SAFE)
    assert manager.is_authorized("get_time", "safe")
    assert not manager.is_authorized("minecraft_command", "safe")
    assert not manager.is_authorized("get_time", "unknown")
    assert not manager.is_authorized("get_time", None)


def test_session_manager_gets_latest_active_session():
    manager = SessionManager()
    first = manager.start("room-a", "de")
    second = manager.start("room-a", "en")
    assert manager.get(first["session_id"])["status"] == "ended"
    assert manager.get_for_station("room-a")["session_id"] == second["session_id"]
    assert manager.active_count() == 1
    assert manager.end(second["session_id"])["status"] == "ended"
    assert manager.active_count() == 0

    manager.start("room-a", "de")
    manager.start("room-b", "en")
    ended = manager.end_for_station("room-a")
    assert len(ended) == 1
    assert manager.get_for_station("room-a") is None
    assert manager.get_for_station("room-b") is not None


def test_station_registry_handles_timeout_and_disconnect():
    registry = StationRegistry(heartbeat_timeout="invalid")
    station = registry.register("room-a", room="Office")
    assert station["connected"] is True
    registry.disconnect("room-a")
    assert registry.snapshot()[0]["connected"] is False
    registry.heartbeat("room-a")
    assert registry.snapshot()[0]["connected"] is True


def test_event_bus_runs_sync_and_async_handlers():
    bus = EventBus()
    seen = []

    async def async_handler(event):
        await asyncio.sleep(0)
        seen.append(event["payload"]["value"])

    bus.subscribe("test", lambda event: seen.append(event["payload"]["value"]))
    bus.subscribe("test", async_handler)
    bus.publish("test", {"value": 42})
    assert seen.count(42) == 2


def test_sqlite_memory_validates_and_migrates_once(tmp_path):
    db = tmp_path / "memory.sqlite3"
    memory = SQLiteMemory(db)
    memory.add_message("user", "Hallo", "room-a", "session-a")
    memory.add_message("assistant", "Hi", "room-a", "session-a")
    assert [item["role"] for item in memory.recent_messages()] == ["user", "assistant"]

    with pytest.raises(ValueError):
        memory.add_message("invalid", "x")
    with pytest.raises(TypeError):
        memory.add_message("user", 123)

    memory.audit("test", "room-a", {"ok": True})
    entry = memory.audit_entries(1)[0]
    assert entry["details"] == {"ok": True}

    legacy = tmp_path / "memory.json"
    legacy.write_text(json.dumps({"history": [
        {"role": "user", "content": "legacy"},
        {"role": "assistant", "content": "answer"},
        {"role": "unknown", "content": "ignored"},
    ], "language": "de"}), encoding="utf-8")
    assert memory.migrate_legacy_json(legacy) == 2
    assert memory.migrate_legacy_json(legacy) == 0
    assert memory.get_fact("language")["value"] == "de"


def test_skill_registry_and_plugin_loader():
    registry = SkillRegistry()
    skill = Skill("double", "Double a number", lambda value: value * 2, "safe", {"value": "integer"})
    registry.register(skill)
    assert registry.execute("double", {"value": 3}) == {"status": "success", "result": 6}
    assert registry.execute("missing")["status"] == "error"
    assert registry.execute("double", ["bad"])["status"] == "error"

    source_registry = SkillRegistry()

    class FakePlugin:
        @staticmethod
        def register(target):
            target.register(Skill("fake", "Fake", lambda: "ok"))

    import sys
    sys.modules["fake_plugin_test"] = FakePlugin
    assert SkillPluginLoader(source_registry, ["fake_plugin_test"]).load() == ["fake_plugin_test"]


def test_builtin_registry_has_expected_skills():
    registry = SkillRegistry()

    class FakeJarvis:
        def get_time(self):
            return "now"

        def web_search(self, query, max_results=5):
            return query

        def terminal_command(self, command, timeout=10):
            return command

        def minecraft_command(self, command):
            return command

        def switch_language(self, language):
            return language

        def set_activation_mode(self, mode):
            return mode

    assert register_builtin_skills(registry, FakeJarvis()).skills.keys()


def test_station_helpers_and_invalid_audio_are_safe():
    assert station_client.rms(np.array([0, 1000], dtype=np.int16)) > 0
    client = station_client.StationClient("http://127.0.0.1:8000", "room", "token")
    assert client.websocket_url() == "ws://127.0.0.1:8000/ws/stations/room?token=token"
    encoded = station_client.StationClient(
        "https://example.test:8443/base",
        "room west",
        "a+/=",
    )
    assert encoded.websocket_url() == (
        "wss://example.test:8443/base/ws/stations/room%20west?token=a%2B%2F%3D"
    )
    with pytest.raises(ValueError):
        station_client.StationClient("example.test:8000", "room", "token").websocket_url()
    client.play_pcm("not valid base64")
    assert client.playback is None
    with pytest.raises(ConnectionError):
        asyncio.run(client.send("station.heartbeat"))


def test_station_audio_reads_do_not_block_async_loop():
    class SlowStream:
        def read(self, chunk_size):
            time.sleep(0.1)
            return bytes(chunk_size * 2), None

    client = station_client.StationClient("http://localhost:8000", "room", "token")

    async def verify_read_is_offloaded():
        read_task = asyncio.create_task(client._read_audio(SlowStream()))
        await asyncio.sleep(0.01)
        assert not read_task.done()
        data, _ = await read_task
        assert len(data) == client.chunk_size * 2

    asyncio.run(verify_read_is_offloaded())


def test_station_client_sends_periodic_presence_heartbeats():
    client = station_client.StationClient("http://localhost:8000", "room", "token")
    client.heartbeat_interval = 0.01

    class RecordingWebSocket:
        def __init__(self):
            self.messages = []

        async def send(self, message):
            self.messages.append(json.loads(message))

    async def verify_heartbeats():
        websocket = RecordingWebSocket()
        client.websocket = websocket
        task = asyncio.create_task(client.heartbeat_loop())
        await asyncio.sleep(0.035)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        client.websocket = None
        assert len(websocket.messages) >= 2
        assert all(message["type"] == "station.heartbeat" for message in websocket.messages)

    asyncio.run(verify_heartbeats())


def test_station_client_detects_websocket_close_and_cancels_capture():
    client = station_client.StationClient("ws://127.0.0.1:8000", "test-room", "test-token")
    capture_cancelled = asyncio.Event()

    async def wait_for_capture():
        try:
            await asyncio.Event().wait()
        finally:
            capture_cancelled.set()

    client.capture_wakeword = wait_for_capture

    async def close_after_registration(websocket):
        registration = json.loads(await websocket.recv())
        assert registration["type"] == "station.register"
        await websocket.close()

    async def verify_disconnect_handling():
        async with websockets.serve(close_after_registration, "127.0.0.1", 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            client.server_url = f"ws://127.0.0.1:{port}"
            with pytest.raises(ConnectionError, match="stopped unexpectedly"):
                await client._run_connection()
        assert capture_cancelled.is_set()
        assert client.websocket is None

    asyncio.run(verify_disconnect_handling())


def test_station_client_uses_its_separate_environment(monkeypatch):
    loaded = {}
    settings = {}

    def fake_load_dotenv(path, override):
        loaded["path"] = Path(path)
        loaded["override"] = override

    class FakeStationClient:
        def __init__(self, *args, **kwargs):
            settings["args"] = args
            settings["kwargs"] = kwargs

        def run(self):
            return None

    monkeypatch.setattr(station_client, "load_dotenv", fake_load_dotenv)
    monkeypatch.setattr(station_client, "StationClient", FakeStationClient)
    monkeypatch.setattr(station_client.asyncio, "run", lambda coroutine: coroutine)
    monkeypatch.setattr(sys, "argv", ["station_client.py"])
    monkeypatch.setenv("JARVIS_CLIENT_SERVER_URL", "http://station-server:8000")
    monkeypatch.setenv("JARVIS_CLIENT_STATION_ID", "kitchen")
    monkeypatch.setenv("JARVIS_CLIENT_STATION_TOKEN", "client-token")
    monkeypatch.setenv("JARVIS_CLIENT_ROOM", "Kitchen")
    monkeypatch.setenv("JARVIS_CLIENT_MODE", "always_listening")
    monkeypatch.setenv("JARVIS_CLIENT_MIC_DEVICE", "2")
    monkeypatch.setenv("ACTIVATION_MODE", "wakeword")
    monkeypatch.setenv("JARVIS_STATION_TOKEN", "server-token")

    station_client.main()

    assert loaded == {
        "path": Path(station_client.__file__).with_name(".env.client"),
        "override": False,
    }
    assert settings["args"] == (
        "http://station-server:8000",
        "kitchen",
        "client-token",
    )
    assert settings["kwargs"] == {
        "room": "Kitchen",
        "device": 2,
        "mode": "always_listening",
    }


def test_pc_control_rejects_empty_application():
    result = open_application("   ")
    assert result["status"] == "error"


def test_asset_installer_rejects_unknown_language_and_has_catalog_urls():
    assert "de" in install_assets.VOSK_MODEL_NAMES
    assert install_assets.PIPER_MODEL_NAMES["de"] == "de_DE-jarvis-high.onnx"
    assert install_assets.PIPER_VOICE_URLS["de"] == [
        "https://huggingface.co/ufozone/piper-de_DE-jarvis-high/resolve/main/model.onnx"
    ]
    with pytest.raises(KeyError):
        install_assets.ensure_vosk_model("not-a-language")
    with pytest.raises(KeyError):
        install_assets.ensure_piper_voice("not-a-language")


def test_asset_installer_falls_back_to_thorsten_when_jarvis_download_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(install_assets, "VOICES_DIR", str(tmp_path))
    attempted_urls = []

    def fake_download(urls, path):
        url = urls[0]
        attempted_urls.append(url)
        if "ufozone/piper-de_DE-jarvis-high" in url:
            raise install_assets.requests.RequestException("preferred voice unavailable")
        Path(path).write_bytes(b"voice asset")
        return path

    monkeypatch.setattr(install_assets, "download_first_available", fake_download)
    result = install_assets.ensure_piper_voice("de")

    assert Path(result).name == "de_DE-thorsten-medium.onnx"
    assert Path(result).is_file()
    assert Path(result + ".json").is_file()
    assert len(attempted_urls) == 3


def test_server_api_validation_and_authentication():
    with TestClient(server.app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/api/status", params={"token": "wrong"}).status_code == 401
        assert client.get("/api/status", params={"token": "unit-dashboard"}).status_code == 200

        missing = client.post(
            "/api/tasks/plan",
            params={"token": "unit-dashboard"},
            json={},
        )
        assert missing.status_code == 400

        unknown = client.post(
            "/api/skills/not-real/execute",
            params={"token": "unit-dashboard"},
            json={"value": 1},
        )
        assert unknown.status_code == 404

        with client.websocket_connect("/ws/stations/livingroom?token=unit-station") as websocket:
            websocket.send_json({
                "protocol": 1,
                "type": "station.register",
                "payload": {"room": "Living Room", "transport": "websocket"},
            })
            assert websocket.receive_json()["type"] == "station.registered"

            websocket.send_json({
                "protocol": 1,
                "type": "station.heartbeat",
                "payload": {},
            })
            assert websocket.receive_json()["type"] == "station.heartbeat.ack"

            websocket.send_json({
                "protocol": 1,
                "type": "station.wakeword",
                "payload": {"language": "de"},
            })
            assert websocket.receive_json()["type"] == "station.session.started"

            websocket.send_json({
                "protocol": 1,
                "type": "station.audio.start",
                "payload": {"sample_rate": 16000},
            })
            websocket.send_json({
                "protocol": 1,
                "type": "station.audio.chunk",
                "payload": {"audio_base64": ""},
            })
            websocket.send_json({
                "protocol": 1,
                "type": "station.audio.stop",
                "payload": {"sample_rate": 16000},
            })
        assert server.sessions.active_count() == 0
