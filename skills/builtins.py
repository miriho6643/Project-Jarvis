from .skill_registry import Skill


def register_builtin_skills(registry, jarvis_module):
    registry.register(Skill(
        "get_time", "Get the local date and time", jarvis_module.get_time,
        permission_level="safe", parameters={}
    ))
    registry.register(Skill(
        "web_search", "Search the web", jarvis_module.web_search,
        permission_level="safe", parameters={"query": "string", "max_results": "integer"}
    ))
    registry.register(Skill(
        "terminal_command", "Run a bounded local shell command", jarvis_module.terminal_command,
        permission_level="confirm", parameters={"command": "string", "timeout": "integer"}
    ))
    registry.register(Skill(
        "minecraft_command", "Run a Minecraft RCON command", jarvis_module.minecraft_command,
        permission_level="admin", parameters={"command": "string"}
    ))
    registry.register(Skill(
        "switch_language", "Switch the assistant language", jarvis_module.switch_language,
        permission_level="confirm", parameters={"language": "string"}
    ))
    registry.register(Skill(
        "set_activation_mode", "Switch wakeword or always-listening mode", jarvis_module.set_activation_mode,
        permission_level="confirm", parameters={"mode": "string"}
    ))
    return registry
