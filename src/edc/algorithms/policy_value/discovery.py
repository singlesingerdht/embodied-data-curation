"""Discover policy methods without importing training dependencies."""
from importlib import import_module
from pathlib import Path


def builtins():
    for directory in sorted((Path(__file__).parent / 'algorithms').iterdir()):
        if directory.is_dir() and (directory / 'algorithm.py').is_file():
            plugin = import_module(f'edc.algorithms.policy_value.algorithms.{directory.name}.algorithm').plugin
            if plugin.spec.id != directory.name or plugin.spec.category != 'policy_value':
                raise ValueError(f'Built-in policy_value directory/ID/category mismatch: {directory.name}')
            yield plugin
