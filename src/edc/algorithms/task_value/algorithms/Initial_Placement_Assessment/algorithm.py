"""首帧道具：框架怎么调用这项检查（读 SOP、取首帧在这里，检查方法在 method.py）。
一次运行出两份报告：S08 场景道具合规（只判位置），S19 目标唯一性；两者共用桌面、候选和模型复核。"""
from contextlib import closing
from importlib.util import find_spec
import json
from pathlib import Path

from edc.algorithms.channel_names import resolve_channel
from edc.algorithms.registry import AlgorithmSpec
from edc.algorithms.task_value.runtime import save_provenance


def sop_diversity(episode, params):
    """SOP 的物体摆放要求 {字段名: 九宫格}：数据集 metadata 里的 diversity 优先，否则读源文件里的 SOP 话题。"""
    if 'diversity' in episode.metadata:
        return episode.metadata['diversity']
    from edc.algorithms.task_value.vlm import sop_text
    text = sop_text(str(episode.path), params['sop_topic'])
    return json.loads(text) if text else None


def reports(entries, notes, channel, frame_index, diversity):
    """物体结果 -> S08、S19 两份报告。"""
    from .method import object_text
    common = {'channel': channel, 'frame_index': frame_index, 'sop_diversity': diversity, 'evidence': ['placement.jpg']}
    if entries is None:
        reason = '首帧里没找到桌子，无法划九宫格'
        return [{'kind': 'placement', 'sow': 'S08', 'verdict': 'NEEDS_REVIEW', 'reason': reason, 'assessment_complete': False,
                 **common, 'objects': []},
                {'kind': 'target_uniqueness', 'sow': 'S19', 'verdict': 'NEEDS_REVIEW', 'reason': reason,
                 'assessment_complete': False, **common, 'objects': []}]
    wrong = [f"{object_text(e['field'])}：SOP {e['sop_cell']}，实际 {e['actual_cell']}（差 {e['cells_off']} 格）"
             for e in entries if e.get('result') == '位置不符']
    unfound = [object_text(e['field']) for e in entries if e.get('result') == '没找到']
    parts = (['位置和 SOP 不符：' + '；'.join(wrong)] if wrong else []) + \
            (['没找到、未判位置：' + '、'.join(unfound)] if unfound else []) + notes
    # 只判位置；找不到的物体不判（不做缺失检测）。摆错了数据本身没坏，按实际位置改写 SOP 记录就能用，所以判可救
    s08 = 'SALVAGE' if wrong else 'PASS'
    remedy = ('按首帧实际位置改写这条数据的 SOP 摆放记录：' + '；'.join(
        f"{object_text(e['field'])} 改为 {e['actual_cell']}" for e in entries if e.get('result') == '位置不符')) if wrong else ''
    checked = [e['field'] for e in entries if 'cells_off' in e]
    unresolved = [e['field'] for e in entries if 'cells_off' not in e]
    ambiguous = [f"{object_text(e['field'])}（符合描述的有 {e['matched']} 个）" for e in entries if e.get('ambiguous')]
    s19 = 'FAIL' if ambiguous else 'PASS'
    return [{'kind': 'placement', 'sow': 'S08', 'verdict': s08, 'reason': '；'.join(parts), **({'remedy': remedy} if remedy else {}),
             'assessment_complete': bool(checked) and not unresolved,
             'coverage': {'checked_fields': checked, 'unresolved_fields': unresolved}, **common, 'objects': entries},
            {'kind': 'target_uniqueness', 'sow': 'S19', 'verdict': s19,
             'reason': '目标不唯一：' + '；'.join(ambiguous) if ambiguous else '', 'assessment_complete': True, **common,
             'objects': [{k: e.get(k) for k in ('field', 'name', 'matched', 'ambiguous')} for e in entries if 'name' in e]}]


class InitialPlacement:
    spec = AlgorithmSpec(
        id='Initial_Placement_Assessment', version='4.0.0', author='EDC', category='task_value', device='cpu',
        name='首帧摆放检查',
        description='首帧 RGB：SOP 写的物体是否放在指定的桌面九宫格（S08，只判位置，找不到的物体不判），符合描述的是否唯一（S19）。'
                    'SAM3 按文字找桌面/机械臂/候选并抠图（默认 CPU），Qwen 视觉模型按 SOP 描述复核候选（默认走云端接口）。',
        data_requirements=({'id': 'initial_rgb', 'channel_param': 'channel', 'modality': 'rgb',
                            'frames_required': True, 'min_samples': 1},),
        parameter_schema={'type': 'object', 'additionalProperties': False,
                          'required': ['channel', 'sam3', 'model'], 'properties': {
            'channel': {'type': 'string', 'description': '看桌面的相机（一般是头部相机）'},
            'sam3': {'type': 'string', 'description': 'SAM3 原生权重文件 sam3.pt：按文字找桌面、机械臂和物体并抠图'},
            'model': {'type': 'string', 'description': '翻译物体名、按 SOP 描述复核候选：api:模型名 走 OpenAI 兼容接口'
                      '（读 OPENAI_BASE_URL、OPENAI_API_KEY），或本地 Qwen3-VL 模型目录'},
            'device': {'type': 'string', 'enum': ['cpu', 'cuda'], 'default': 'cpu', 'description': 'SAM3 跑在哪'},
            'cpu_threads': {'type': 'integer', 'minimum': 0, 'default': 8,
                            'description': 'device 为 cpu 时每个进程用几个线程（0 不限）；edc batch 默认 16 个进程同时跑'},
            'sop_topic': {'type': 'string', 'default': '/diversity_data'},
            'near_y': {'type': 'number', 'default': 1.10, 'description': '桌子近边在画面里的纵坐标（大于 1 表示在画面下方之外）'},
            'spread': {'type': 'number', 'exclusiveMinimum': 0, 'default': 1.25,
                       'description': '侧边出画时估计用：近边宽度是远边的几倍'},
            'max_off': {'type': 'number', 'minimum': 0, 'default': .55,
                        'description': '物体离 SOP 格子超过几格算位置不符（压线附近的不报）'},
            'max_candidates': {'type': 'integer', 'minimum': 1, 'default': 4,
                               'description': '每个物体最多让模型复核几个候选'},
            'font': {'type': 'string', 'default': '', 'description': '复核图用的中文字体文件，不填用默认字体'}}})

    def preflight(self, episode, params):
        from edc.algorithms.task_value.vlm import unavailable
        if not Path(params['sam3']).is_file():
            return 'missing_dependency', f"SAM3 权重不存在：{params['sam3']}"
        missing = [name for name in ('torch', 'sam3') if find_spec(name) is None]
        if missing:
            return 'missing_dependency', '缺少依赖：' + '、'.join(missing)
        problem = unavailable(params['model'])
        if problem:
            return 'missing_dependency', problem
        try:
            diversity = sop_diversity(episode, params)
            if not diversity:
                return 'missing_input', f"没有 SOP 摆放要求：metadata 没有 diversity，源文件里也没有 {params['sop_topic']}"
            from .method import SKIP_KEYS
            if not isinstance(diversity, dict) or all(key in SKIP_KEYS for key in diversity):
                # 新采集的数据 diversity 只有 {"Change": [...], "Version": "0"}，一个物体都没写，什么都查不了，不能判 PASS
                return 'missing_input', f"SOP 摆放要求里没有物体位置（{params['sop_topic']} 只有 {'、'.join(map(str, diversity))}）"
        except ImportError as exc:  # 读 SOP 话题要 mcap、rosbags
            return 'missing_dependency', str(exc)
        except ValueError as exc:
            return 'missing_input', f'SOP 摆放要求读不出来：{exc}'
        return 'runnable', ''

    def run(self, context, params):
        from functools import partial
        from PIL import Image
        from edc.algorithms.task_value import vlm
        from .method import SKIP_KEYS, check, draw, models, summary_lines
        from .names import lookup
        episode, work = context.episode, Path(context.workdir)
        api = vlm.is_api(params.get('model', ''))
        provenance = save_provenance(context, params, __file__,
            {'sam3': params['sam3'], **({} if api else {'model': params['model']})},
            ['torch', 'sam3', 'numpy', 'opencv-python-headless'],
            shared_modules=('edc.algorithms.task_value.vlm',))
        name = resolve_channel(episode, params['channel'])
        with closing(episode.iter_frames(name)) as frames:
            frame = next(frames, None)
        if frame is None:
            raise ValueError(f'{name} 没有能解码的画面')
        image = Image.fromarray(frame['image']).convert('RGB')
        image.save(work / 'initial_frame.jpg')
        diversity = sop_diversity(episode, params)
        since = len(vlm.CALLS)
        names = lookup([key for key in diversity if key not in SKIP_KEYS], params['model'],
                       cache_path=work / 'object-names.json')  # 新翻译的物体名存在本次运行目录，不改安装目录
        geo, entries = check(models(params['sam3'], params['device'], params['cpu_threads']),
                             partial(vlm.ask, params['model']), image, diversity, names,
                             params['near_y'], params['spread'], params['max_off'], params['max_candidates'])
        def finish(rows):  # 接口用量只记在 S08 那条上，两条都记会重复算钱
            rows = [dict(r, provenance=provenance) for r in rows]
            if api:
                rows[0]['api_usage'] = vlm.usage(since)
            return rows
        if geo is None:
            image.save(work / 'placement.jpg')
            return finish(reports(None, [], name, frame['index'], diversity))
        result = finish(reports(entries, geo['notes'], name, frame['index'], diversity))
        lines = [f"S08 {result[0]['verdict']}  S19 {result[1]['verdict']}"] + summary_lines(entries) + geo['notes']
        draw(image, geo, entries, lines, work / 'placement.jpg', params.get('font'))
        return result


plugin = InitialPlacement()
