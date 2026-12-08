"""位姿投影对齐：报告展示说明与常见未运行原因的通俗解释。"""

GUIDE = (
    '把标定后的末端位姿投影到相机画面，与 SAM3/SAM2 分割追踪的手臂／夹爪 mask 逐帧比对'
    '（容差 20 px，分母为 mask 可见帧；得分 ≥ 60 通过，< 60 复核；SAM3 未过闸门或丢跟判排除）。'
    '请结合投影叠加视频与标定参数复核：投影稳定偏离手臂多为外参或时钟偏差，随机漂移则指向位姿异常。'
)

NOT_RUN = (
    (('calibration', 'transforms.cameras', 'coordinate_frame', 'No frame path'),
     '未配置已确认的相机内外参或位姿坐标变换，不检查位姿投影对齐'),
    (('sam2_dir', 'sam3_dir', 'SAM2/SAM3', 'Missing execution dependencies', 'Missing worker dependencies'),
     '缺少本地 SAM2/SAM3 权重或 GPU 推理环境，未运行位姿投影对齐'),
)


def explain(report, labels):
    item = report.get('edc_item') or {}
    if item.get('reason'):
        return item['reason']
    return '；'.join(str(x) for x in (report.get('reasons') or []))


def note(reports, items, labels, common):
    return common
