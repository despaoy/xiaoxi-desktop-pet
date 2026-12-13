"""Notification history and delivery policy; windows remain view adapters."""
from collections import deque
from datetime import datetime


class NotificationService:
    def __init__(self, store, state, clock=datetime.now):
        self.store, self.state, self.clock = store, state, clock
        self.queue = deque()
        self.history = list(store.get('notification_history', []))[-100:]

    def publish(self, title, body, actions=None):
        return self.publish_batch([(title, body, actions)])

    def publish_batch(self, messages, settings=None):
        messages = list(messages)
        stamp = self.clock().strftime('%m-%d %H:%M')
        entries = [{'at': stamp, 'title': title, 'body': body}
                   for title, body, _ in messages]
        history = (self.history + entries)[-100:]
        # A due reminder and its history entry must survive restart together.
        if settings:
            self.store.write_batch({**settings, 'notification_history': history})
        else:
            self.store.set('notification_history', history)
        self.history[:] = history
        if not messages or self.state.dnd:
            return False
        self.queue.extend(messages)
        return True

    def next(self):
        # Recheck at delivery, not only enqueue: DND may have changed meanwhile.
        if self.state.dnd:
            self.queue.clear()
            return None
        return self.queue.popleft() if self.queue else None

    def set_dnd(self, value):
        self.state.set_dnd(value)
        if value:
            self.queue.clear()
