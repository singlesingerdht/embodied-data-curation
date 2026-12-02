"""Isolated PI05 warmup with RoboDrop's native CountSketch/DINO scoring."""
import json
import math
import os
from pathlib import Path
import sys

from edc.reporting.results import write_json


def _runtime_evidence(request):
    from importlib.util import find_spec
    from edc.algorithms.task_value.runtime import fingerprint
    work = Path(request['workdir'])
    params = request['params']
    from importlib.metadata import version
    for name, expected in [('torch', '2.7.1'), ('transformers', '4.53.2')]:
        if version(name).split('+')[0] != expected:
            raise ImportError(f'RoboDrop PI05 requires {name}=={expected}')
    sources = {}
    for module in ('openpi', 'lerobot'):
        spec = find_spec(module)
        root = Path(next(iter(spec.submodule_search_locations)))
        from edc.algorithms.task_value.runtime import sha256
        sources[module] = {str(p.relative_to(root)): sha256(p) for p in sorted(root.rglob('*.py'))}
    declared = json.loads(Path(__file__).with_name('SOURCE.json').read_text())
    if any(sources['openpi'].get(name) != digest for name, digest in declared['runtime_source_files'].items()):
        raise ImportError('Install OpenPI from the RoboDrop revision in SOURCE.json')
    openpi_root = Path(next(iter(find_spec('openpi').submodule_search_locations)))
    transformers_root = Path(next(iter(find_spec('transformers').submodule_search_locations)))
    replacements = openpi_root / 'models_pytorch/transformers_replace'
    for file in replacements.rglob('*.py'):
        target = transformers_root / file.relative_to(replacements)
        if not target.is_file() or sha256(target) != sha256(file):
            raise ImportError('Apply the supplied OpenPI Transformers replacements in the worker environment')
    dino_root = Path(params['dino_source'])
    from edc.algorithms.task_value.runtime import sha256
    sources['dinov2'] = {str(p.relative_to(dino_root)): sha256(p) for p in sorted(dino_root.rglob('*.py'))}
    mapping = request['mapping']
    root = Path(mapping['root'])
    info = json.loads((root / 'meta/info.json').read_text())
    evidence = {name: fingerprint(root / 'meta' / name) for name in ('info.json', 'episodes.jsonl', 'tasks.jsonl')}
    for ep in mapping['episodes']:
        index = ep['episode_index']
        chunk = index // info['chunks_size']
        path = (root / info['data_path'].format(episode_chunk=chunk, episode_index=index)).resolve()
        if not path.is_relative_to(root):
            raise ValueError('LeRobot data path escapes dataset root')
        evidence[ep['episode_id']] = fingerprint(path)
        for key, feature in info['features'].items():
            if feature.get('dtype') == 'video':
                video = (root / info['video_path'].format(episode_chunk=chunk, episode_index=index, video_key=key)).resolve()
                if not video.is_relative_to(root):
                    raise ValueError('LeRobot video path escapes dataset root')
                evidence[ep['episode_id'] + '/' + key] = fingerprint(video)
    provenance = {**request['provenance'], 'dependency_sources': sources, 'dataset_files': evidence}
    import hashlib
    provenance.pop('experiment_fingerprint', None)
    provenance['experiment_fingerprint'] = hashlib.sha256(json.dumps(provenance, sort_keys=True).encode()).hexdigest()
    write_json(work / 'provenance.json', provenance)
    return provenance


def _load_dataset(request):
    import dataclasses
    import numpy as np
    from lerobot.common.datasets.lerobot_dataset import LeRobotDataset
    from openpi.training import config, data_loader
    from openpi import transforms
    from openpi.shared import download, normalize
    from .native import IndexedDataset

    p, mapping = request['params'], request['mapping']
    # All tokenization resources are supplied and fingerprinted; no hidden download.
    def local_resource(url, **kwargs):
        if str(url) == 'gs://big_vision/paligemma_tokenizer.model':
            return Path(p['tokenizer']).resolve()
        if Path(str(url)).resolve() == Path(p['norm_stats']).resolve().parent:
            return Path(p['norm_stats']).resolve().parent
        raise ValueError(f'Unexpected model download requested: {url}; provide a local resource')
    download.maybe_download = local_resource
    cfg = config.get_config('pi05_libero_10')
    model_cfg = dataclasses.replace(cfg.model, dtype='bfloat16')
    # Avoid fallback normalization discovery from a research checkout.
    factory = dataclasses.replace(cfg.data, repo_id=mapping['root'], assets=config.AssetsConfig())
    base = dataclasses.replace(factory.base_config, norm_stats=normalize.load(Path(p['norm_stats']).parent))
    factory = dataclasses.replace(factory, base_config=base)
    # Explicit assets location with no implicit dataset-name inference.
    factory = dataclasses.replace(factory, assets=config.AssetsConfig(
        assets_dir=str(Path(p['norm_stats']).parent.parent), asset_id=Path(p['norm_stats']).parent.name))
    data_cfg = factory.create(Path(p['norm_stats']).parent.parent, model_cfg)
    data_cfg = dataclasses.replace(data_cfg, norm_stats=normalize.load(Path(p['norm_stats']).parent))
    root = Path(mapping['root'])
    info = json.loads((root / 'meta/info.json').read_text())
    required = {'image': [256, 256, 3], 'wrist_image': [256, 256, 3], 'state': [8], 'actions': [7]}
    for key, shape in required.items():
        if info.get('features', {}).get(key, {}).get('shape') != shape:
            raise ValueError(f'PI05 LIBERO adapter requires {key} shape {shape}; use an explicit model adapter for other data')
    selected = sorted(ep['episode_index'] for ep in mapping['episodes'])
    raw = LeRobotDataset(root.name, root=root, episodes=selected,
        delta_timestamps={key: [i / info['fps'] for i in range(model_cfg.action_horizon)]
                          for key in data_cfg.action_sequence_keys})
    identities = raw.hf_dataset.select_columns(['episode_index', 'frame_index', 'task_index']).to_list()
    expected = {ep['episode_index']: ep for ep in mapping['episodes']}
    positions = {i: [] for i in selected}
    frames = {i: [] for i in selected}
    sample_eps, sample_tasks = [], []
    for pos, row in enumerate(identities):
        index, frame, task = int(row['episode_index']), int(row['frame_index']), int(row['task_index'])
        if index not in expected or task != expected[index]['task_index']:
            raise ValueError('LeRobot sample identity/task differs from EDC mapping')
        positions[index].append(pos); frames[index].append(frame)
        sample_eps.append(index); sample_tasks.append(task)
    for index, ep in expected.items():
        if frames[index] != list(range(ep['length'])):
            raise ValueError(f'Episode {index}: frame rows do not match metadata/selector exactly')
    # The pinned LeRobot version builds dense subset bounds but queries them
    # with original episode IDs. Key the verified bounds by those original IDs.
    # This preserves action-window padding and never renumbers source episodes.
    import torch
    from .inputs import episode_bounds
    bounds = episode_bounds(positions)
    raw.episode_data_index = {
        side: {index: torch.tensor(pair[offset]) for index, pair in bounds.items()}
        for offset, side in enumerate(('from', 'to'))}
    prompted = data_loader.TransformedDataset(raw, [transforms.PromptFromLeRobotTask(raw.meta.tasks)])
    transformed = data_loader.transform_dataset(prompted, data_cfg)
    indexed = IndexedDataset(transformed, np.asarray(sample_eps, dtype=np.int64))
    write_json(Path(request['workdir']) / 'frame_mapping.json', {
        'episodes': [{'episode_id': ep['episode_id'], 'episode_index': ep['episode_index'],
                      'data_indices': positions[ep['episode_index']], 'original_frames': frames[ep['episode_index']]}
                     for ep in mapping['episodes']]})
    return cfg, model_cfg, indexed, positions, np.asarray(sample_eps), np.asarray(sample_tasks)


def execute(request):
    # Save resources and identity evidence before model construction, including failures.
    provenance = _runtime_evidence(request)
    os.environ.setdefault('JAX_PLATFORMS', 'cpu')
    os.environ.setdefault('XLA_PYTHON_CLIENT_PREALLOCATE', 'false')
    import numpy as np
    import torch
    import safetensors.torch
    from openpi.models_pytorch.pi0_pytorch import PI0Pytorch
    from openpi.training import data_loader
    from .native import FixedIndexSubset, batch_to_model_inputs, compute_per_sample_losses, make_fixed_score_noise, make_fixed_score_time
    from .sketch_scorer import LinearGhostSketchScorer
    from .refresh import refresh_val_episode_sketches
    from .vision import FrozenDinoFrameEmbedder
    from .results import summarize, scatter

    p, mapping, work = request['params'], request['mapping'], Path(request['workdir'])
    torch.manual_seed(p['seed']); np.random.seed(p['seed'])
    cfg, model_cfg, indexed, positions, sample_eps, sample_tasks = _load_dataset(request)
    device = torch.device(p['device'])
    print('Loading PI05; dataset identities verified', flush=True)
    model = PI0Pytorch(model_cfg).to(device)
    model.gradient_checkpointing_disable()
    safetensors.torch.load_model(model, str(Path(p['checkpoint']) / 'model.safetensors'), strict=True)
    model.train()
    scorer = LinearGhostSketchScorer(model, 'gemma_expert|action_in_proj|action_out_proj|time_mlp',
        sketch_dim=p['sketch_dim'], seed=p['seed'] + 31337, device=device)
    embedder = FrozenDinoFrameEmbedder(model_name='dinov2_vits14', device=device, image_size=224,
        pooling='patch_mean', source_dir=p['dino_source'], checkpoint=p['dino_checkpoint'])
    optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.lr_schedule.peak_lr,
        betas=(cfg.optimizer.b1, cfg.optimizer.b2), eps=cfg.optimizer.eps, weight_decay=cfg.optimizer.weight_decay)
    train = {ep['episode_index']: ep for ep in mapping['episodes'] if ep['split'] == 'train'}
    validation = {ep['episode_index']: ep for ep in mapping['episodes'] if ep['split'] == 'validation'}
    train_positions = [i for ep in sorted(train) for i in positions[ep]]
    generator = torch.Generator().manual_seed(p['seed'])
    train_loader = torch.utils.data.DataLoader(FixedIndexSubset(indexed, np.array(train_positions)),
        batch_size=p['batch_size'], shuffle=True, generator=generator, num_workers=0, drop_last=False,
        collate_fn=data_loader._collate_fn)
    def val_loader(ds, *, batch_size, seed, shuffle, **kwargs):
        return torch.utils.data.DataLoader(ds, batch_size=batch_size, shuffle=shuffle, num_workers=0,
            collate_fn=data_loader._collate_fn, generator=torch.Generator().manual_seed(seed))
    rng = np.random.default_rng(p['seed'] + 97)
    observations = {i: {} for i in train}
    steps = 0; refreshes = []
    frame_by_pos = {pos: frame for idx in train for frame, pos in enumerate(positions[idx])}
    try:
        for step, batch in enumerate(train_loader):
            if step >= p['max_steps']:
                break
            if step % p['refresh_interval'] == 0:
                fixed_noise = make_fixed_score_noise(model_cfg, seed=p['seed'] + step, device=device)
                chosen, val_count, cache = refresh_val_episode_sketches(model, indexed, scorer, embedder, device,
                    val_episode_to_indices={i: np.array(positions[i]) for i in validation},
                    val_episode_ids=np.array(sorted(validation)),
                    val_episode_task_indices={i: ep['task_index'] for i, ep in validation.items()},
                    val_batch_size=p['validation_batch_size'], num_workers=0, seed=p['seed'] + step, rng=rng,
                    num_val_episodes_to_average=p['validation_episodes_per_refresh'], storage_dtype=torch.float16,
                    choose_random_val_episode_ids=None, fixed_index_subset_cls=FixedIndexSubset,
                    build_val_loader=val_loader, batch_to_model_inputs=batch_to_model_inputs,
                    compute_per_sample_losses=compute_per_sample_losses, sample_task_indices=sample_tasks,
                    fixed_score_noise=fixed_noise, fixed_score_time=.6, val_frame_stride=p['validation_frame_stride'])
                refreshes.append({'step': step, 'validation_episodes': chosen, 'frames': val_count})
            observation, actions, indices, _ = batch_to_model_inputs(batch, device)
            embeddings = embedder(observation)
            scorer.clear_runtime_cache(); optimizer.zero_grad(set_to_none=True)
            losses = compute_per_sample_losses(model, observation, actions,
                noise=fixed_noise.expand(len(actions), -1, -1).contiguous(),
                time=make_fixed_score_time(len(actions), device=device))
            losses.mean().backward()
            scores = scorer.score_current_batch(len(actions), device, val_cache=cache,
                train_embeddings=embeddings, temperature=p['similarity_temperature'], top_k=p['similarity_top_k'],
                train_task_indices=torch.as_tensor(sample_tasks[indices.cpu().numpy()], device=device))
            for pos, score in zip(indices.cpu().tolist(), scores.detach().cpu().tolist(), strict=True):
                if not math.isfinite(score):
                    raise ValueError('Non-finite native score')
                observations[int(sample_eps[pos])][frame_by_pos[pos]] = score
            optimizer.zero_grad(set_to_none=True); scorer.clear_runtime_cache()
            # Native independent stochastic training update, after the score pass.
            schedule = cfg.lr_schedule
            lr = (schedule.peak_lr / (schedule.warmup_steps + 1) +
                  (schedule.peak_lr - schedule.peak_lr / (schedule.warmup_steps + 1)) * step / schedule.warmup_steps
                  if step < schedule.warmup_steps else schedule.decay_lr +
                  (schedule.peak_lr - schedule.decay_lr) * .5 *
                  (1 + np.cos(np.pi * min(1., (step - schedule.warmup_steps) / max(1, schedule.decay_steps - schedule.warmup_steps)))))
            for group in optimizer.param_groups:
                group['lr'] = lr
            loss = compute_per_sample_losses(model, observation, actions).mean()
            if not torch.isfinite(loss):
                raise ValueError('Non-finite PI05 training loss')
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.optimizer.clip_gradient_norm)
            optimizer.step(); optimizer.zero_grad(set_to_none=True); scorer.clear_runtime_cache()
            steps += 1
            write_json(work / 'partial_scores.json', summarize(mapping, observations, p['drop_percent']))
            print(f'step={steps} loss={loss.item():.6g} scored_frames={sum(map(len, observations.values()))}', flush=True)
    finally:
        scorer.close()
    result = summarize(mapping, observations, p['drop_percent'])
    result.update(model='PI05', method='RoboDrop', mode='inrun', optimizer_steps=steps,
                  max_steps=p['max_steps'], validation_refreshes=refreshes, provenance=provenance,
                  experiment_fingerprint=provenance['experiment_fingerprint'])
    write_json(work / 'frame_scores.json', observations)
    write_json(work / 'episode_scores.json', result['episodes'])
    scatter(result['episodes'], work / 'episode_scores.png')
    write_json(work / 'native-result.json', result)
    return result


if __name__ == '__main__':
    execute(json.loads(Path(sys.argv[1]).read_text()))
