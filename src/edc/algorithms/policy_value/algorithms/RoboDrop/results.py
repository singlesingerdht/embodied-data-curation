"""Native scores, explicit coverage, and experimental removal recommendations."""
import math


def summarize(mapping, observations, percent):
    if not math.isfinite(percent) or not 0 <= percent <= 100:
        raise ValueError('drop_percent must be between 0 and 100')
    rows = []
    for ep in mapping['episodes']:
        if ep['split'] != 'train':
            continue
        seen = observations.get(ep['episode_index'], {})
        if any(not isinstance(i, int) or not 0 <= i < ep['length'] or not math.isfinite(v)
               for i, v in seen.items()):
            raise ValueError('Invalid frame identity or non-finite gradient score')
        score = sum(seen.values()) / len(seen) if seen else None
        rows.append({**ep, 'score': score, 'average_cosine_score': score,
                     'scored_frames': len(seen), 'sample_coverage': len(seen) / ep['length'],
                     'rank': None, 'recommendation': 'unassessed'})
    complete = bool(rows) and all(r['scored_frames'] == r['length'] for r in rows)
    if complete:
        ranked = sorted(rows, key=lambda r: (r['score'], r['episode_index']))
        count = math.ceil(len(ranked) * percent / 100)
        for i, row in enumerate(ranked):
            row['rank'] = i + 1
            row['recommendation'] = 'remove_candidate' if i < count else 'retain_candidate'
    else:
        count = 0
    return {'assessment_complete': complete, 'episodes': rows, 'drop_percent': percent,
            'recommended_remove_count': count, 'score_direction': 'higher_is_better',
            'ranking_scope': 'selected training episodes in this experiment',
            'reason': 'One warmup epoch scored; recommendations do not modify data.' if complete else
                      'Budget ended before all training frames were scored; removal recommendations withheld.'}


def scatter(rows, target):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 4.8))
    for task in sorted({r['task_index'] for r in rows}):
        points = [r for r in rows if r['task_index'] == task and r['score'] is not None]
        ax.scatter([r['episode_index'] for r in points], [r['score'] for r in points],
                   s=24, alpha=.8, label=f'Task {task}')
    removed = [r for r in rows if r['recommendation'] == 'remove_candidate']
    if removed:
        ax.scatter([r['episode_index'] for r in removed], [r['score'] for r in removed],
                   facecolors='none', edgecolors='black', s=65, label='Removal candidate')
    ax.set(xlabel='Episode index', ylabel='Average gradient cosine score', title='RoboDrop · PI05')
    ax.grid(alpha=.2); ax.legend(loc='best'); fig.tight_layout()
    fig.savefig(target, dpi=160); plt.close(fig)
