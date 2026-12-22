import dataclasses
import pytest
from edc.algorithms.registry import Registry,algorithms
from edc.algorithms.data_quality.adapters.cpu import builtins as quality_builtins
from edc.algorithms.task_value import discovery


def test_quality_order_and_unique_value_methods():
    expected=[p.spec.id for p in quality_builtins()]
    registry=algorithms()
    assert len(expected) == 9
    assert list(registry.plugins)[:9]==expected
    owned=[p.spec.id for p in discovery.builtins()]
    assert owned==sorted(['Hand_Intervention','Initial_Placement_Assessment','Initial_State_Distribution','Progress_Stagnation_Attribution'])
    assert 'edc__Initial_State_Distribution' not in registry.plugins


def test_builtin_directory_mismatch_and_duplicate_fail(monkeypatch):
    from types import SimpleNamespace as NS
    plugin=next(discovery.builtins())
    bad=NS(spec=dataclasses.replace(plugin.spec,id='wrong'))
    monkeypatch.setattr(discovery,'import_module',lambda name:NS(plugin=bad))
    with pytest.raises(ValueError,match='directory/ID/category'):list(discovery.builtins())
    registry=Registry("edc.algorithms");registry.register(plugin)
    with pytest.raises(ValueError,match='Duplicate|duplicate'):registry.register(plugin)


@pytest.mark.parametrize(('old', 'new'), [('quality', 'data_quality'), ('value', 'task_value')])
def test_external_plugins_must_use_current_category_names(old, new):
    from types import SimpleNamespace
    spec = dataclasses.replace(next(discovery.builtins()).spec, id='example__method', category=old)
    registry = Registry('edc.algorithms')
    with pytest.raises(ValueError, match=f"Replace '{old}' with '{new}'"):
        registry.register_external(SimpleNamespace(spec=spec))
    assert not registry.plugins


def test_only_implemented_assessment_layers_are_registered():
    registry = algorithms()
    owned = [plugin.spec for name, plugin in registry.plugins.items() if '__' not in name]
    assert [s.category for s in owned] == ['data_quality'] * 11 + ['task_value'] * 4 + ['policy_value']
    assert 'Projection_Alignment' in registry.plugins
    assert 'quality_cpu' not in registry.plugins['Projection_Alignment'].spec.presets
    assert 'quality' in registry.plugins['Projection_Alignment'].spec.presets
    assert [s.id for s in owned[:11]] == [p.spec.id for p in quality_builtins()] + [
        'Projection_Alignment', 'S10_vision']
    assert [s.id for s in owned].count('S10_vision') == 1
    assert registry.plugins['S10_vision'].spec.presets == ()
    assert owned[-1].id == 'RoboDrop'
    assert 'OpenPI_Episode_Shapley' not in registry.plugins
