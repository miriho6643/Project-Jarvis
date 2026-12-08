import asyncio
import inspect
import threading
import time
from collections import defaultdict


class EventBus:
    def __init__(self):
        self._handlers = defaultdict(list)
        self._lock = threading.RLock()

    def subscribe(self, event_type, handler):
        with self._lock:
            self._handlers[event_type].append(handler)
        return lambda: self.unsubscribe(event_type, handler)

    def unsubscribe(self, event_type, handler):
        with self._lock:
            if handler in self._handlers[event_type]:
                self._handlers[event_type].remove(handler)

    def publish(self, event_type, payload=None):
        event = {
            "type": event_type,
            "payload": payload or {},
            "timestamp": time.time(),
        }
        with self._lock:
            handlers = list(self._handlers.get(event_type, ()))
        for handler in handlers:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    try:
                        asyncio.get_running_loop()
                        asyncio.create_task(result)
                    except RuntimeError:
                        asyncio.run(result)
            except Exception:
                continue
        return event
