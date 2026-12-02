"""EDC dataset contract for native PI05 RoboDrop scoring."""
from pathlib import Path

from edc.algorithms.registry import AlgorithmSpec
from edc.reporting.results import write_json
from .inputs import prepare_mapping


def _integer(default, minimum=1):
    return {'type': 'integer', 'minimum': minimum, 'default': default}


class RoboDrop:
    spec = AlgorithmSpec(
        id='RoboDrop', version='1.0.0', name='RoboDrop · PI05 policy value',
        author='RoboDrop authors; EDC integration', category='policy_value', granularity='dataset',
        description='Task-aware DINO-weighted gradient cosine scores during an explicit PI05 warmup budget.',
        device='cuda', input_descriptions=('Local LeRobot v2 episodes with an explicit EDC train/validation partition.',),
        parameter_schema={'type': 'object', 'additionalProperties': False,
            'required': ['python', 'checkpoint', 'dino_source', 'dino_checkpoint', 'tokenizer', 'norm_stats',
                         'train_episode_ids', 'validation_episode_ids', 'drop_percent', 'max_steps'],
            'properties': {
                **{key: {'type': 'string'} for key in ('python', 'checkpoint', 'dino_source', 'dino_checkpoint', 'tokenizer', 'norm_stats')},
                **{key: {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}}
                   for key in ('train_episode_ids', 'validation_episode_ids')},
                'model': {'type': 'string', 'enum': ['PI05'], 'default': 'PI05'},
                'drop_percent': {'type': 'number', 'minimum': 0, 'maximum': 100},
                'max_steps': {'type': 'integer', 'minimum': 1},
                'batch_size': _integer(2), 'seed': _integer(42, 0),
                'validation_batch_size': _integer(1), 'validation_episodes_per_refresh': _integer(10),
                'validation_frame_stride': _integer(10), 'refresh_interval': _integer(200),
                'sketch_dim': _integer(4096), 'similarity_top_k': _integer(10),
                'similarity_temperature': {'type': 'number', 'exclusiveMinimum': 0, 'default': 0.1},
                'device': {'type': 'string', 'default': 'cuda:0'},
                'timeout_seconds': _integer(86400)}})

    def preflight_dataset(self, dataset, params):
        try:
            prepare_mapping(dataset, params)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            return 'missing_input', str(exc)
        resources = {key: Path(params[key]).expanduser() for key in
                     ('checkpoint', 'dino_source', 'dino_checkpoint', 'tokenizer', 'norm_stats')}
        for key, path in resources.items():
            if not path.exists():
                return 'missing_dependency', f'{key}: local resource missing: {path}'
        if not (resources['checkpoint'] / 'model.safetensors').is_file():
            return 'missing_dependency', 'checkpoint must contain PI05 model.safetensors'
        if not (resources['dino_source'] / 'hubconf.py').is_file():
            return 'missing_dependency', 'dino_source must contain the DINOv2 source hubconf.py'
        try:
            from edc.algorithms.task_value.runtime import check_runtime
            check_runtime(params, __file__, ['torch', 'openpi', 'lerobot', 'safetensors', 'matplotlib', 'pyarrow'])
        except ImportError as exc:
            return 'missing_dependency', str(exc)
        return 'runnable', ''

    def run(self, context, params):
        from edc.algorithms.task_value.runtime import save_provenance, run_worker
        mapping = prepare_mapping(context.dataset, params)
        write_json(Path(context.workdir) / 'source_mapping.json', mapping)
        models = {key: params[key] for key in ('checkpoint', 'dino_checkpoint', 'tokenizer', 'norm_stats')}
        provenance = save_provenance(context, params, __file__, models,
            ('torch', 'transformers', 'openpi', 'lerobot', 'jax', 'numpy', 'safetensors'), package=__package__)
        return run_worker(context, params, __package__, {'mapping': mapping, 'provenance': provenance})


plugin = RoboDrop()
