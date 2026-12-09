"""Lightweight freeze settings, available without image dependencies."""

FREEZE_DEFAULTS = {
    'freeze_min_frames': 15,
    'freeze_diff_max': 0.1,
}

FREEZE_PARAMETERS = {
    'freeze_min_frames': {'type': 'integer', 'minimum': 2, 'default': FREEZE_DEFAULTS['freeze_min_frames'],
        'description': '冻结候选最短源帧跨度；默认15帧，25 FPS时约0.6秒；抽样只计算首末已检查帧覆盖的跨度'},
    'freeze_diff_max': {'type': 'number', 'minimum': 0, 'maximum': 255, 'default': FREEZE_DEFAULTS['freeze_diff_max'],
        'description': '降采样灰度图的平均绝对差上限（0～255）；同时比较上一帧和候选起始帧；0要求像素完全相同'},
}


def freeze_parameters(params):
    return {name: params.get(name, default) for name, default in FREEZE_DEFAULTS.items()}
