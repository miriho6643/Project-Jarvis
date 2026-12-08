from enum import Enum


class PermissionLevel(Enum):
    OBSERVE = "observe"
    SAFE = "safe"
    CONFIRM = "confirm"
    ADMIN = "admin"


class PermissionManager:
    SAFE_SKILLS = {"get_time", "web_search", "keep_listening", "system_status"}
    CONFIRM_SKILLS = {"terminal_command", "switch_language", "set_activation_mode", "open_application"}
    ADMIN_SKILLS = {"set_volume", "minecraft_command", "homeassistant_control", "file_delete"}

    def required_level(self, skill_id):
        if skill_id in self.SAFE_SKILLS:
            return PermissionLevel.SAFE
        if skill_id in self.CONFIRM_SKILLS:
            return PermissionLevel.CONFIRM
        if skill_id in self.ADMIN_SKILLS:
            return PermissionLevel.ADMIN
        return PermissionLevel.ADMIN

    def is_authorized(self, skill_id, granted_level):
        required = self.required_level(skill_id)
        if isinstance(granted_level, str):
            try:
                granted_level = PermissionLevel(granted_level.lower())
            except ValueError:
                return False
        if not isinstance(granted_level, PermissionLevel):
            return False
        levels = list(PermissionLevel)
        return levels.index(granted_level) >= levels.index(required)
