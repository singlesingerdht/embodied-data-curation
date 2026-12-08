"""Discover repository-owned optional data_quality algorithms without loading model runtimes."""
from importlib import import_module
from pathlib import Path

from edc.algorithms.data_quality.adapters.cpu import ORDER


def builtins():
    root = Path(__file__).parent / 'algorithms'
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.name in ORDER or not (directory / 'algorithm.py').is_file():
            continue
        module = import_module(f'edc.algorithms.data_quality.algorithms.{directory.name}.algorithm')
        plugin = getattr(module, 'plugin', None)
        if plugin is None:
            raise ValueError(f'Optional data_quality module must export plugin: {directory.name}')
        if plugin.spec.id != directory.name or plugin.spec.category != 'data_quality':
            raise ValueError(f'Built-in data_quality directory/ID/category mismatch: {directory.name}')
        if 'quality_cpu' in plugin.spec.presets:
            raise ValueError(f'Optional data_quality plugin must not join quality_cpu preset: {directory.name}')
        yield plugin
