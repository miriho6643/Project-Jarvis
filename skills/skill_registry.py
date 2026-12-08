import inspect


class Skill:
    def __init__(self, skill_id, description, handler, permission_level="safe", parameters=None):
        self.id = skill_id
        self.description = description
        self.handler = handler
        self.permission_level = permission_level
        self.parameters = parameters or {}

    def execute(self, **arguments):
        return self.handler(**arguments)


class SkillRegistry:
    def __init__(self):
        self.skills = {}

    def register(self, skill):
        if not isinstance(skill, Skill):
            raise TypeError("skill must be a Skill instance")
        self.skills[skill.id] = skill
        return skill

    def get(self, skill_id):
        return self.skills.get(skill_id)

    def execute(self, skill_id, arguments=None):
        skill = self.get(skill_id)
        if skill is None:
            return {"status": "error", "error": f"Unknown skill: {skill_id}"}
        try:
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                raise TypeError("skill arguments must be a JSON object")
            result = skill.execute(**arguments)
            if inspect.isawaitable(result):
                import asyncio
                result = asyncio.run(result)
            return {"status": "success", "result": result}
        except Exception as error:
            return {"status": "error", "error": str(error)}

    def snapshot(self):
        return [
            {
                "id": skill.id,
                "description": skill.description,
                "permission_level": skill.permission_level,
                "parameters": skill.parameters,
            }
            for skill in self.skills.values()
        ]
