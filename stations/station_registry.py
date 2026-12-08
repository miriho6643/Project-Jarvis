import time


class StationRegistry:
    def __init__(self, heartbeat_timeout=30):
        self.stations = {}
        try:
            heartbeat_timeout = float(heartbeat_timeout)
        except (TypeError, ValueError):
            heartbeat_timeout = 30
        self.heartbeat_timeout = max(0.0, heartbeat_timeout)

    def register(self, station_id, room="Unknown", transport="websocket", metadata=None):
        station = self.stations.setdefault(station_id, {})
        station.update({
            "station_id": station_id,
            "room": room,
            "transport": transport,
            "metadata": metadata or {},
            "registered_at": station.get("registered_at", time.time()),
        })
        return self.heartbeat(station_id)

    def heartbeat(self, station_id, metadata=None):
        station = self.stations.setdefault(station_id, {
            "station_id": station_id,
            "room": "Unknown",
            "transport": "websocket",
            "metadata": {},
            "registered_at": time.time(),
        })
        station["last_seen"] = time.time()
        station["connected"] = True
        if metadata:
            station["metadata"].update(metadata)
        return station

    def disconnect(self, station_id):
        if station_id in self.stations:
            self.stations[station_id]["connected"] = False

    def snapshot(self):
        now = time.time()
        result = []
        for station in self.stations.values():
            connected = station["connected"] and now - station["last_seen"] <= self.heartbeat_timeout
            result.append({**station, "connected": connected})
        return result
