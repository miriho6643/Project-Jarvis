import argparse
import asyncio
import base64
import binascii
import json
import os
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import numpy as np
import sounddevice as sd
import websockets
from dotenv import load_dotenv
from core.protocol import HEARTBEAT


def rms(int16_audio):
    return float(np.sqrt(np.mean(np.square(int16_audio.astype(np.float32)))))


class StationClient:
    def __init__(self, server_url, station_id, token, room="Living Room", device=None, mode="wakeword"):
        self.server_url = server_url.rstrip("/")
        self.station_id = station_id
        self.token = token
        self.room = room
        self.device = device
        self.mode = mode
        self.sample_rate = 16000
        self.chunk_size = 1280
        self.websocket = None
        self.playback = None
        self.speaking = False
        self.heartbeat_interval = float(os.getenv("JARVIS_CLIENT_HEARTBEAT_INTERVAL", "10"))
        if self.heartbeat_interval <= 0:
            raise ValueError("JARVIS_CLIENT_HEARTBEAT_INTERVAL must be greater than zero")

    def websocket_url(self):
        parts = urlsplit(self.server_url)
        scheme = {"http": "ws", "https": "wss", "ws": "ws", "wss": "wss"}.get(parts.scheme.lower())
        if scheme is None or not parts.netloc:
            raise ValueError("server URL must include a valid http(s) or ws(s) scheme and host")
        path = f"{parts.path.rstrip('/')}/ws/stations/{quote(self.station_id, safe='')}"
        query = urlencode({"token": self.token})
        return urlunsplit((scheme, parts.netloc, path, query, ""))

    async def send(self, event_type, payload=None):
        if self.websocket is None:
            raise ConnectionError("station WebSocket is not connected")
        await self.websocket.send(json.dumps({
            "protocol": 1,
            "type": event_type,
            "payload": payload or {},
            "timestamp": time.time(),
        }))

    async def _read_audio(self, stream):
        return await asyncio.to_thread(stream.read, self.chunk_size)

    async def heartbeat_loop(self):
        while True:
            await self.send(HEARTBEAT)
            await asyncio.sleep(self.heartbeat_interval)

    def stop_playback(self):
        self.speaking = False
        if self.playback is not None:
            try:
                self.playback.stop()
                self.playback.close()
            except Exception:
                pass
            self.playback = None

    def play_pcm(self, base64_audio, sample_rate=16000):
        try:
            pcm = base64.b64decode(str(base64_audio), validate=True)
        except (binascii.Error, ValueError):
            return
        if not pcm:
            return
        if not self.speaking:
            self.speaking = True
            self.playback = sd.RawOutputStream(
                samplerate=int(sample_rate),
                channels=1,
                dtype="int16",
                device=self.device,
            )
            self.playback.start()
        self.playback.write(pcm)

    async def receive_loop(self):
        async for raw in self.websocket:
            try:
                message = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(message, dict):
                continue
            event_type = message.get("type")
            payload = message.get("payload")
            if not isinstance(payload, dict):
                payload = {}
            if event_type == "server.speech.chunk":
                await asyncio.to_thread(
                    self.play_pcm,
                    payload.get("audio_base64", ""),
                    payload.get("sample_rate", 16000),
                )
            elif event_type == "server.speech.stop":
                if self.playback is not None:
                    await asyncio.sleep(0.1)
                    self.stop_playback()
            elif event_type == "server.interrupt":
                self.stop_playback()

    async def capture_wakeword(self):
        import openwakeword
        model = openwakeword.Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        with sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.chunk_size,
            dtype="int16",
            channels=1,
            device=self.device,
        ) as stream:
            print("Listening for Hey Jarvis...")
            while True:
                data, _ = await self._read_audio(stream)
                audio = np.frombuffer(data, dtype=np.int16)
                prediction = await asyncio.to_thread(model.predict, audio)
                if prediction.get("hey_jarvis", 0) > 0.5:
                    model.reset()
                    await self.send("station.wakeword", {"language": os.getenv("JARVIS_CLIENT_LANGUAGE", "de")})
                    await self.capture_utterance(stream)

    async def capture_utterance(self, stream=None):
        owns_stream = stream is None
        active_stream = stream
        if owns_stream:
            active_stream = sd.RawInputStream(
                samplerate=self.sample_rate,
                blocksize=self.chunk_size,
                dtype="int16",
                channels=1,
                device=self.device,
            )
            active_stream.start()

        await self.send("station.audio.start", {"sample_rate": self.sample_rate})
        pcm_chunks = []
        silence_chunks = 0
        speech_started = False
        try:
            while True:
                data, _ = await self._read_audio(active_stream)
                audio = np.frombuffer(data, dtype=np.int16)
                level = rms(audio)

                if level > 500:
                    speech_started = True
                    silence_chunks = 0
                    pcm_chunks.append(bytes(data))
                elif speech_started:
                    silence_chunks += 1
                    pcm_chunks.append(bytes(data))
                    if silence_chunks >= 10:
                        break

                if len(pcm_chunks) >= 100:
                    break

            for pcm in pcm_chunks:
                await self.send("station.audio.chunk", {"audio_base64": base64.b64encode(pcm).decode("ascii")})
            await self.send("station.audio.stop", {"sample_rate": self.sample_rate})
        finally:
            if owns_stream:
                active_stream.stop()
                active_stream.close()

    async def capture_continuous(self):
        with sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.chunk_size,
            dtype="int16",
            channels=1,
            device=self.device,
        ) as stream:
            print("Always-listening mode active.")
            while True:
                if self.speaking:
                    await asyncio.sleep(0.1)
                    continue
                data, _ = await self._read_audio(stream)
                audio = np.frombuffer(data, dtype=np.int16)
                if rms(audio) > 500:
                    await self.capture_utterance(stream)

    async def _run_connection(self):
        async with websockets.connect(
            self.websocket_url(),
            ping_interval=20,
            ping_timeout=10,
            open_timeout=10,
            close_timeout=5,
        ) as websocket:
            self.websocket = websocket
            await self.send("station.register", {
                "room": self.room,
                "transport": "websocket",
                "mode": self.mode,
            })
            receiver = asyncio.create_task(self.receive_loop())
            capture = asyncio.create_task(
                self.capture_wakeword()
                if self.mode == "wakeword"
                else self.capture_continuous()
            )
            heartbeat = asyncio.create_task(self.heartbeat_loop())
            tasks = (receiver, capture, heartbeat)
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    error = task.exception()
                    if error is not None:
                        raise error
                raise ConnectionError("station WebSocket or audio capture stopped unexpectedly")
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self.websocket = None
                self.stop_playback()

    async def run(self):
        while True:
            try:
                await self._run_connection()
            except KeyboardInterrupt:
                raise
            except Exception as error:
                detail = str(error).replace(self.token, "<redacted>") if self.token else str(error)
                print(
                    f"Station connection ended ({type(error).__name__}: {detail}); "
                    "reconnecting in 3 seconds"
                )
                self.websocket = None
                await asyncio.sleep(3)


def main():
    load_dotenv(Path(__file__).with_name(".env.client"), override=False)
    parser = argparse.ArgumentParser(description="Jarvis Raspberry Pi station client")
    parser.add_argument("--server", default=os.getenv("JARVIS_CLIENT_SERVER_URL", "ws://127.0.0.1:8000"))
    parser.add_argument("--station-id", default=os.getenv("JARVIS_CLIENT_STATION_ID", "livingroom"))
    parser.add_argument("--token", default=os.getenv("JARVIS_CLIENT_STATION_TOKEN", ""))
    parser.add_argument("--room", default=os.getenv("JARVIS_CLIENT_ROOM", "Living Room"))
    parser.add_argument("--mode", choices=["wakeword", "always_listening"], default=os.getenv("JARVIS_CLIENT_MODE", "wakeword"))
    parser.add_argument("--device", default=os.getenv("JARVIS_CLIENT_MIC_DEVICE", ""))
    arguments = parser.parse_args()

    if not arguments.token:
        raise SystemExit("JARVIS_CLIENT_STATION_TOKEN is required")

    device = int(arguments.device) if arguments.device.isdigit() else arguments.device or None
    client = StationClient(
        arguments.server,
        arguments.station_id,
        arguments.token,
        room=arguments.room,
        device=device,
        mode=arguments.mode,
    )
    asyncio.run(client.run())


if __name__ == "__main__":
    main()
