import importlib


class SkillPluginLoader:
    def __init__(self, registry, allowed_modules=None):
        self.registry = registry
        self.allowed_modules = tuple(allowed_modules or ())

    def load(self):
        loaded = []
        for module_name in self.allowed_modules:
            module = importlib.import_module(module_name)
            register = getattr(module, "register", None)
            if callable(register):
                register(self.registry)
                loaded.append(module_name)
        return loaded
