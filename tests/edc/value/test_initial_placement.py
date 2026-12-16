"""首帧摆放：九宫格距离和 S08/S19 判定规则（不加载模型：桌面、找物体的模型、Qwen 都用假结果代替）。"""
import cv2
import numpy as np
from PIL import Image

from edc.algorithms.task_value.algorithms.Initial_Placement_Assessment import method
from edc.algorithms.task_value.algorithms.Initial_Placement_Assessment.algorithm import reports

SIZE = 300
IMG = Image.new('RGB', (SIZE, SIZE))
# 整张画面就是桌面：像素 (x, y) -> 桌面坐标 (x/300, y/300)
GEO = {'matrix': cv2.getPerspectiveTransform(np.float32([[0, 0], [SIZE, 0], [SIZE, SIZE], [0, SIZE]]),
                                             np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])),
       'robot': np.zeros((SIZE, SIZE), bool), 'notes': []}


class Finder:
    """假的找物体模型：和 Sam3 一样有 detect(img, names, min_score)，按给定的框原样返回。"""

    def __init__(self, boxes):
        self.boxes = boxes  # {英文名: [(置信度, 框)]}

    def detect(self, img, names, min_score):
        return {w: v for w, v in self.boxes.items() if w in names}


def judge(monkeypatch, found, cells, names, match=(1,)):
    """found: {英文名: 框底边中点 (x, y) 像素}；cells: {字段名: SOP 格子}；match: 模型认可的候选编号。"""
    monkeypatch.setattr(method, 'geometry', lambda m, img, near_y, spread: GEO)
    finder = Finder({w: [(.9, [x - 10, y - 30, x + 10, y])] for w, (x, y) in found.items()})
    ask = lambda prompt, images, max_new_tokens: ({'match': list(match)}, '')
    geo, entries = method.check(finder, ask, IMG, cells, names, 1.10, 1.25, .55, 4)
    return entries, reports(entries, geo['notes'], 'rgb/head', 0, cells)


def test_cells_off():
    assert method.cells_off(.5, .1, '中上') == 0
    assert round(method.cells_off(.5, .5, '中上'), 2) == .5   # 中中格中心离中上格半格
    assert round(method.cells_off(.5, .9, '中上'), 2) == 1.7


def test_wrong_cell_fails_and_right_cell_passes(monkeypatch):
    names = {'杯子位置': {'en': 'cup', 'flat': False}}
    entries, (s08, _) = judge(monkeypatch, {'cup': (150, 270)}, {'杯子位置': '中上'}, names)
    assert entries[0]['actual_cell'] == '中下' and entries[0]['result'] == '位置不符' and s08['verdict'] == 'SALVAGE'
    assert '中下' in s08['remedy']
    entries, (s08, _) = judge(monkeypatch, {'cup': (150, 90)}, {'杯子位置': '中上'}, names)
    assert entries[0]['result'] == '通过' and s08['verdict'] == 'PASS'


def test_unfound_objects_are_not_judged(monkeypatch):
    """不做缺失检测：DINO 没框到、模型不认的物体都只记「没找到」，S08 仍 PASS。"""
    names = {'杯子位置': {'en': 'cup', 'flat': False}}
    entries, (s08, _) = judge(monkeypatch, {}, {'杯子位置': '中上'}, names)
    assert entries[0]['result'] == '没找到' and s08['verdict'] == 'PASS'
    entries, (s08, _) = judge(monkeypatch, {'cup': (150, 270)}, {'杯子位置': '中上'}, names, match=())
    assert entries[0]['result'] == '没找到' and s08['verdict'] == 'PASS'


def test_flat_and_duplicate_names_skip_position(monkeypatch):
    names = {'布位置': {'en': 'cloth', 'flat': True}, '碗1位置': {'en': 'bowl', 'flat': False},
             '碗2位置': {'en': 'bowl', 'flat': False}}
    entries, (s08, _) = judge(monkeypatch, {'cloth': (150, 270), 'bowl': (20, 270)},
                              {k: '中上' for k in names}, names)
    assert all('cells_off' not in e for e in entries) and s08['verdict'] == 'PASS'


def test_two_matched_candidates_make_s19_fail(monkeypatch):
    monkeypatch.setattr(method, 'geometry', lambda m, img, near_y, spread: GEO)
    finder = Finder({'cup': [(.9, [140, 60, 160, 90]), (.8, [40, 60, 60, 90])]})
    ask = lambda prompt, images, max_new_tokens: ({'match': [1, 2]}, '')
    cells = {'杯子位置': '中上'}
    geo, entries = method.check(finder, ask, IMG, cells, {'杯子位置': {'en': 'cup', 'flat': False}}, 1.1, 1.25, .55, 4)
    s08, s19 = reports(entries, geo['notes'], 'rgb/head', 0, cells)
    assert s08['verdict'] == 'PASS' and s19['verdict'] == 'FAIL'


def test_no_table_needs_review(monkeypatch):
    monkeypatch.setattr(method, 'geometry', lambda m, img, near_y, spread: None)
    cells = {'杯子位置': '中上'}
    geo, entries = method.check(None, None, IMG, cells, {'杯子位置': {'en': 'cup', 'flat': False}}, 1.1, 1.25, .55, 4)
    assert geo is None and reports(entries, [], 'rgb/head', 0, cells)[0]['verdict'] == 'NEEDS_REVIEW'


def test_segment_unions_one_mask_per_box():
    """segment 只用模型的 predict(box=...) 抠图，几个框的 mask 合在一起。"""
    class Masker:
        def predict(self, box, multimask_output):
            x1, y1, x2, y2 = box.astype(int)
            mask = np.zeros((1, 4, 4), bool)
            mask[0, y1:y2, x1:x2] = True
            return mask, None, None
    out = method.segment(Masker(), (4, 4), [[0, 0, 2, 2], [2, 2, 4, 4]])
    assert out.sum() == 8 and out[0, 0] and out[3, 3] and not out[0, 3]
