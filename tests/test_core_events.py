"""Core events, compatibility imports and notification semantics."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from desktop_pet.core.actions import Action, ActionRegistry
from desktop_pet.core.events import EventBus
from desktop_pet.core.plugin_api import PluginContext


class EventTests(unittest.TestCase):
    def test_plugin_api_reexports_the_same_objects(self):
        from desktop_pet import action_usage, actions, plugin_api, storage
        from desktop_pet.core import action_usage as usage, plugin_api as api
        from desktop_pet.core.storage import Store
        self.assertIs(actions.ActionRegistry, ActionRegistry)
        self.assertIs(actions.Action, Action)
        self.assertIs(plugin_api.PluginContext, PluginContext)
        self.assertIs(plugin_api.PluginManager, api.PluginManager)
        self.assertIs(storage.Store, Store)
        self.assertIs(action_usage.record_usage, usage.record_usage)

    def test_changes_during_delivery_affect_only_the_next_event(self):
        bus = EventBus()
        observations = []
        def collect(value):
            observations.append(value)
            bus.unsubscribe('character', collect)
            bus.subscribe('character', observations.append)
        bus.subscribe('character', collect)
        bus.subscribe('character', collect)
        bus.publish('character', 1)
        bus.publish('character', 2)
        self.assertEqual(observations, [1, 2])

    def test_usage_hook_replacement_does_not_replace_other_observers(self):
        registry = ActionRegistry()
        action = Mock(return_value=42)
        registry.add(Action('foo', 'settings', 'foo', action))
        old, new, logger = Mock(), Mock(), Mock()
        registry.on_invoked = old
        registry.events.subscribe('action.invoked', logger)
        registry.on_invoked = new
        self.assertEqual(registry.invoke('foo'), 42)
        old.assert_not_called()
        new.assert_called_once_with('foo')
        registry.on_invoked = None
        registry.invoke('foo')
        self.assertEqual(logger.call_count, 2)
        self.assertEqual(new.call_count, 1)

    def test_failing_observer_does_not_interrupt_success_or_notify_on_error(self):
        registry = ActionRegistry()
        callback = Mock(side_effect=['ok', RuntimeError('action failed')])
        registry.add(Action('foo', 'settings', 'foo', callback))
        registry.on_invoked = Mock(side_effect=OSError('busy'))
        observer = Mock()
        registry.events.subscribe('action.invoked', observer)
        with self.assertLogs(level='ERROR'):
            self.assertEqual(registry.invoke('foo'), 'ok')
        with self.assertRaises(RuntimeError):
            registry.invoke('foo')
        observer.assert_called_once_with('foo')
        self.assertEqual(callback.call_count, 2)

    def test_plugin_emits_once_with_or_without_the_host_bus(self):
        host = SimpleNamespace(react=Mock())
        ctx = PluginContext(host, 'example')
        ctx.emit('reminder')
        host.react.assert_called_once_with('reminder')
        host.events = EventBus()
        host.events.subscribe('character', host.react)
        ctx.emit('success')
        self.assertEqual(host.react.call_count, 2)
        host.react.assert_called_with('success')
        host.react.side_effect = ValueError('invalid event')
        with self.assertRaises(ValueError):
            ctx.emit('invalid')
        PluginContext(SimpleNamespace(), 'example').emit('ignored')
