"""Synchronous in-process events. Delivery runs on the publisher's thread."""
import logging


class EventBus:
    def __init__(self):
        self._listeners = {}

    def subscribe(self, topic, handler):
        if not callable(handler):
            raise TypeError("Event handler must be callable")
        handlers = self._listeners.setdefault(topic, [])
        if handler not in handlers:
            handlers.append(handler)

    def unsubscribe(self, topic, handler):
        handlers = self._listeners.get(topic)
        if handlers and handler in handlers:
            handlers.remove(handler)
            if not handlers:
                del self._listeners[topic]

    def publish(self, topic, value, *, isolate=False):
        # A callback may subscribe or unsubscribe while handling this event.
        for handler in tuple(self._listeners.get(topic, ())):
            try:
                handler(value)
            except Exception:
                if not isolate:
                    raise
                logging.exception("Event observer failed: %s", topic)
