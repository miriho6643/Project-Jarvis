import time
import uuid


class SessionManager:
    def __init__(self):
        self.sessions = {}

    def start(self, station_id, language=None):
        self.end_for_station(station_id)
        session_id = str(uuid.uuid4())
        session = {
            "session_id": session_id,
            "station_id": station_id,
            "language": language,
            "status": "active",
            "started_at": time.time(),
            "updated_at": time.time(),
        }
        self.sessions[session_id] = session
        return session

    def get(self, session_id):
        return self.sessions.get(session_id)

    def get_for_station(self, station_id):
        matches = [
            session
            for session in self.sessions.values()
            if session["station_id"] == station_id and session["status"] == "active"
        ]
        if not matches:
            return None
        return max(matches, key=lambda session: session["started_at"])

    def touch(self, session_id):
        session = self.sessions.get(session_id)
        if session:
            session["updated_at"] = time.time()
        return session

    def end(self, session_id):
        session = self.sessions.get(session_id)
        if session:
            session["status"] = "ended"
            session["ended_at"] = time.time()
        return session

    def end_for_station(self, station_id):
        ended = []
        for session in self.sessions.values():
            if session["station_id"] == station_id and session["status"] == "active":
                ended.append(self.end(session["session_id"]))
        return ended

    def active_count(self):
        return sum(1 for session in self.sessions.values() if session["status"] == "active")
