import uuid


class TaskPlanner:
    RULES = (
        ("web", "web_search", "Search the web for the requested information"),
        ("minecraft", "minecraft_command", "Execute the requested Minecraft server operation"),
        ("terminal", "terminal_command", "Execute a bounded local terminal command"),
        ("home assistant", "homeassistant_control", "Apply the requested smart-home action"),
        ("system", "system_status", "Collect local system status"),
        ("language", "switch_language", "Switch Jarvis language"),
    )

    def plan(self, request, station_id=None):
        normalized = request.casefold()
        steps = []
        for marker, skill_id, description in self.RULES:
            if marker in normalized:
                steps.append({
                    "id": str(uuid.uuid4()),
                    "skill": skill_id,
                    "description": description,
                    "status": "planned",
                })
        if not steps:
            steps.append({
                "id": str(uuid.uuid4()),
                "skill": "conversation",
                "description": "Answer the request directly and ask for clarification if needed",
                "status": "planned",
            })
        return {
            "task_id": str(uuid.uuid4()),
            "station_id": station_id,
            "request": request,
            "status": "planned",
            "steps": steps,
        }
