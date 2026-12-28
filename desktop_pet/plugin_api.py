"""Compatibility imports for the v1 plugin API."""
from .core.plugin_api import API_VERSION, PluginContext, PluginManager, load_plugin_class, plugin_entry

__all__ = ['API_VERSION', 'PluginContext', 'PluginManager', 'load_plugin_class', 'plugin_entry']
