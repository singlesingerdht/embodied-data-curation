"""Bind explicit train/validation identities to EDC LeRobot selectors."""
import json
from pathlib import Path


def episode_bounds(positions):
    """LeRobot's pinned reader indexes action windows by original episode ID."""
    bounds = {}
    for index, rows in positions.items():
        if not rows or rows != list(range(rows[0], rows[0] + len(rows))):
            raise ValueError(f'Episode {index}: rows must be contiguous in the selected dataset')
        bounds[index] = (rows[0], rows[-1] + 1)
    return bounds


def prepare_mapping(dataset, params):
    episodes = list(dataset.iter_episodes())
    by_id = {ep.id: ep for ep in episodes}
    if not episodes or len(by_id) != len(episodes):
        raise ValueError('EDC requires nonempty, unique episode IDs')
    train, validation = params['train_episode_ids'], params['validation_episode_ids']
    for label, ids in [('train', train), ('validation', validation)]:
        if not ids or len(ids) != len(set(ids)):
            raise ValueError(f'{label}: provide nonempty unique EDC episode IDs')
    if set(train) & set(validation):
        raise ValueError('Training and validation episodes must be disjoint')
    if set(train + validation) != set(by_id):
        raise ValueError('Train/validation IDs must partition exactly the EDC-selected episodes')
    roots = {Path(ep.path).resolve() for ep in episodes}
    if len(roots) != 1 or any(ep.format != 'lerobot' for ep in episodes):
        raise ValueError('RoboDrop requires episodes from one local LeRobot dataset')
    root = roots.pop()
    info = json.loads((root / 'meta/info.json').read_text())
    if info.get('codebase_version') not in {'v2.0', 'v2.1'}:
        raise ValueError('PI05 RoboDrop reader supports LeRobot v2.0/v2.1')
    tasks = {}
    for line in (root / 'meta/tasks.jsonl').read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            if row['task'] in tasks or row['task_index'] in tasks.values():
                raise ValueError('Duplicate task metadata')
            tasks[row['task']] = row['task_index']
    meta = {}
    for line in (root / 'meta/episodes.jsonl').read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            if row['episode_index'] in meta:
                raise ValueError('Duplicate episode metadata')
            meta[row['episode_index']] = row
    mapping, used = [], set()
    for ident in train + validation:
        ep = by_id[ident]
        index = ep.selector.get('episode_index')
        row = meta.get(index)
        if index in used or row is None or ep.selector.get('length') != row['length']:
            raise ValueError(f'{ident}: selector does not match unique episode metadata')
        names = row.get('tasks', [])
        if len(names) != 1 or names[0] not in tasks or row['length'] <= 0:
            raise ValueError(f'{ident}: one declared task and nonempty episode required')
        used.add(index)
        mapping.append({'episode_id': ident, 'episode_index': index, 'length': row['length'],
                        'task': names[0], 'task_index': tasks[names[0]],
                        'split': 'train' if ident in train else 'validation',
                        'source': str(root), 'selector': ep.selector})
    train_tasks = {x['task_index'] for x in mapping if x['split'] == 'train'}
    val_tasks = {x['task_index'] for x in mapping if x['split'] == 'validation'}
    if not train_tasks <= val_tasks:
        raise ValueError('Every training task needs an explicitly selected same-task validation episode')
    if params['validation_episodes_per_refresh'] < len(val_tasks):
        raise ValueError('validation_episodes_per_refresh must cover all validation tasks')
    return {'dataset_id': dataset.id, 'root': str(root), 'episodes': mapping}
