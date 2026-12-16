"""首帧道具：SOP 写的物体放没放在指定九宫格（S08），桌上符合描述的是不是只有一个（S19）。

1. 物体名：SOP 字段名 -> 英文类别名，并标出扁平/大件物体（names.py）
2. 桌面：table、tablecloth、desk 各找一次，框都用 SAM3 抠出来合在一起，再在两臂之间撒几个点补全（拼了几块布的桌面）；
   机械臂只认从画面左、右、下边缘伸进来的部分。桌面扣掉机械臂后拟合远边和左右侧边，交点得到远处两个角；
   只看到一边时另一边按画面中线对称推；近边在画面外，侧边延长到 near_y；四个角透视后均分 3×3
3. 候选：SAM3 按英文类别名找框，底边中点在桌面外的不要；一个框大半在另一个框里的算同一个物体
4. 复核：所有候选裁下来一次问 Qwen 视觉模型哪些是 SOP 描述的那个东西（类别对上就算，被挡住一部分也算）
5. S08：取符合描述且分数最高的候选，框底边中点（物体与桌面接触处）离 SOP 格子超过 max_off 格就报警；
   扁平/大件物体、SOP 里重名的物体不判位置；找不到的物体不判（不做缺失检测：挡住、叫法不同时模型认不准，误报太多）
6. S19：符合描述的候选（重叠的框算一个）有 2 个及以上，就是目标不唯一
"""
import re
from collections import Counter
from functools import lru_cache

import cv2
import numpy as np

COLS, ROWS = '左中右', '上中下'
SKIP_KEYS = {'Change', 'Version'}             # diversity 里不是物体的字段
CELL_ALIAS = {'正左': '左中', '正右': '右中'}  # SOP 里的非九宫格写法
ROBOT_WORDS = ['robot arm', 'robotic gripper']
ROBOT_OVERLAP = .3   # 候选框里超过这个比例是机械臂，记一笔（还是交给模型判断，物体可能正拿在夹爪里）
TABLE_MARGIN = .04   # 底边中点在桌面外这么多（桌面宽/深的比例）以内还算在桌上
TABLE_WORDS = ['table', 'tablecloth', 'desk']  # 桌布和桌子颜色不同时，一个词常只找到其中一块
POINTS = [(x, y) for x in (.35, .5, .65) for y in (.6, .8)]  # 两臂之间、画面下方（占画面宽、高的比例），一定在操作台上

VERIFY = """下面每张图是一个候选，红框里是候选物体。哪些是 SOP 描述的「{obj}」（英文类别 {en}）？
物体类别对上就算。SOP 描述里明确写出的颜色、形状要对上；材质看不准、里面装了什么、有没有水这些不作为否定理由，
名字叫法不同但是同一类东西也算（如盘子和煎盘、碗和容器）。物体常被机械臂挡住一部分，露出的部分对得上就算。机械臂、夹爪本身不算。
只输出 JSON：{{"match": [符合的候选编号，没有就是空列表]}}"""


@lru_cache(maxsize=1)
def models(checkpoint, device='cpu', threads=0):
    """SAM3（按文字找物体、按点和框抠图），同一进程只加载一次。
    device 是 cpu 时 threads 限制本进程的计算线程数（0 不限），几个进程同时跑时互不抢核。"""
    import torch
    if device == 'cpu' and threads:
        torch.set_num_threads(threads)
    return Sam3(checkpoint, device)


class Sam3:
    """SAM3：按文字找物体（detect），也能按点、框抠图（predict），共用同一份图像编码。
    一张图只编码一次，之后每换一个物体名、每个点或框只跑很小的解码部分。"""

    def __init__(self, checkpoint, device):
        import torch
        from sam3.model.sam3_image_processor import Sam3Processor
        from sam3.model_builder import build_sam3_image_model
        from edc.algorithms.task_value.sam3_runtime import loading
        self.torch, self.device, self.encoded, self.state = torch, device, None, None
        with loading(torch, device):
            self.model = build_sam3_image_model(device=device, checkpoint_path=checkpoint, load_from_HF=False,
                                                compile=False, enable_inst_interactivity=True)
            self.processor = Sam3Processor(self.model, device=device)

    def _inference(self):
        from edc.algorithms.task_value.sam3_runtime import inference
        return inference(self.torch, self.device)

    def set_image(self, img):
        if self.encoded is not img:
            with self._inference():
                self.state = self.processor.set_image(img)
            self.encoded = img

    def detect(self, img, names, min_score):
        self.set_image(img)
        found = {}
        for name in names:  # 每个名字单独问
            with self._inference():
                self.processor.reset_all_prompts(self.state)
                self.processor.set_confidence_threshold(min_score)
                state = self.processor.set_text_prompt(name, self.state)
            rows = zip(state['scores'].float().cpu().tolist(), state['boxes'].float().cpu().tolist())
            found[name] = sorted(((round(score, 4), box) for score, box in rows), reverse=True)
        return {k: v for k, v in found.items() if v}

    def predict(self, **prompt):
        with self._inference():
            masks, scores, logits = self.model.predict_inst(self.state, **prompt)
        return np.asarray(masks) > 0, scores, logits


def segment(m, shape, boxes):
    """几个框各抠一个 mask 再合起来；调用前先 m.set_image，整张图只编码一次。"""
    out = np.zeros(shape, bool)
    for box in boxes:
        masks, _, _ = m.predict(box=np.array(box), multimask_output=False)
        out |= masks[0]
    return out


def fit_line(xs, ys, tol, max_slope, iters=300):
    """RANSAC 拟合 y = k*x + b（被物体挡住的点自动当成离群点），返回 (k, b, 内点数)；点太少返回 None。"""
    if len(xs) < 20:
        return None
    rng = np.random.default_rng(0)
    best, keep = 0, None
    for _ in range(iters):
        i, j = rng.choice(len(xs), 2, replace=False)
        if xs[i] == xs[j]:
            continue
        k = (ys[j] - ys[i]) / (xs[j] - xs[i])
        if abs(k) > max_slope:
            continue
        inliers = np.abs(ys - (k * xs + ys[i] - k * xs[i])) < tol
        if inliers.sum() > best:
            best, keep = inliers.sum(), inliers
    if keep is None:
        return None
    k, b = np.polyfit(xs[keep], ys[keep], 1)
    return k, b, best


def geometry(m, img, near_y, spread):
    """桌面几何：{'corners': [远左, 远右, 近右, 近左] 像素, 'matrix': 画面->拉正桌面, 'robot': 机械臂 mask, 'notes': [...]}。
    找不到桌子返回 None。"""
    w, h = img.size
    tables = [box for k in TABLE_WORDS for _, box in m.detect(img, [k], .2).get(k, [])]
    if not tables:
        return None
    # 操作台 = 所有桌子/桌布框抠出来合在一起，再加上两臂之间那一点抠出的一块（桌面拼了几块布时各块都算上）
    m.set_image(img)
    robot = segment(m, (h, w), [box for boxes in m.detect(img, ROBOT_WORDS, .3).values() for _, box in boxes])
    # 机械臂从画面左、右、下边缘伸进来；不碰边缘的孤立一块多半是被误认成机械臂的物体（炒锅、锅铲、花形垫子）
    n, labels = cv2.connectedComponents(robot.astype(np.uint8))
    edge = set(labels[:, 0]) | set(labels[:, -1]) | set(labels[-1])
    robot = np.isin(labels, [i for i in range(1, n) if i in edge])
    surface = segment(m, (h, w), tables)
    inside = np.zeros((h, w), bool)  # 撒点抠出的部分只算在桌子框以内的，防止连上后面的柜子
    for x1, y1, x2, y2 in tables:
        inside[int(y1):int(y2) + 1, int(x1):int(x2) + 1] = True
    for x, y in POINTS:  # 两臂之间撒几个点，每个点取 SAM 给的最大一块（点落在物体上时，最大那块通常是整张桌面）
        x, y = int(x * w), int(y * h)
        if robot[y, x]:
            continue
        masks, _, _ = m.predict(point_coords=np.array([[x, y]]), point_labels=np.array([1]), multimask_output=True)
        masks = [k for k in masks if k.mean() < .7 and not k[:int(.1 * h)].mean() > .3]  # 不要连着墙的
        if masks:
            surface |= max(masks, key=lambda k: k.sum()) & inside
    surface &= ~robot
    # 只留和两臂之间那块连着的部分，背景里别的桌子、柜子不要
    n, labels = cv2.connectedComponents(surface.astype(np.uint8))
    band = labels[int(.6 * h):, int(.3 * w):int(.7 * w)]
    keep = [i for i in range(1, n) if (band == i).sum() > .01 * band.size]
    if keep:
        surface = np.isin(labels, keep)
    cols = np.where(surface.any(0))[0]
    if len(cols) < 20:
        return None
    top = surface[:, cols].argmax(0)
    far = fit_line(cols.astype(float), top.astype(float), 4, .35)  # 远边：每列最上面的桌面像素
    if far is None:
        return None
    k, b, _ = far
    notes, sides = [], []
    for side in ('左', '右'):  # 侧边：远边以下每行最左/最右的桌面像素，贴着画面边界（桌子出画）或机械臂（被挡）的行不用
        ys, xs = [], []
        for y in range(int(min(b, k * w + b)) + 5, h):
            row = np.where(surface[y])[0]
            if len(row):
                x = row[0] if side == '左' else row[-1]
                if 3 < x < w - 4 and not robot[y, max(0, x - 8):x + 9].any():
                    ys.append(y)
                    xs.append(x)
        fit = fit_line(np.array(ys, float), np.array(xs, float), 4, 3)  # x = a*y + c
        ok = fit is not None and fit[2] >= max(30, .15 * h)
        sides.append(fit[:2] if ok else None)
        if not ok:
            notes.append(f'桌子{side}边出画或被挡，用默认透视估计')
    # 远边两端：远边线下方 25 像素内还有桌面的最左、最右列（远边中间被瓶子、机械臂挡住一段不影响）
    line = k * np.arange(w) + b
    near = [x for x in cols if surface[max(0, int(line[x]) - 6):max(0, int(line[x]) + 25), x].any()]
    ends = (min(near), max(near)) if near else (cols.min(), cols.max())
    corners = []
    for side, x0 in zip(sides, ends):  # 远角 = 远边与侧边的交点；侧边缺失时取远边的端点
        if side:
            a, c = side
            y = (k * c + b) / (1 - k * a)
            corners.append((a * y + c, y))
        else:
            corners.append((x0, k * x0 + b))
    # 只看到一边时：相机在机器人头上、机器人正对桌子中间，看不到的那个远角按画面中线对称推，
    # 和看得见的远边端点比取更靠外的（远角常被瓶子、机械臂挡住，端点会偏里）
    if sides[0] and not sides[1]:
        x = max(corners[1][0], w - corners[0][0])
        corners[1] = (x, k * x + b)
    elif sides[1] and not sides[0]:
        x = min(corners[0][0], w - corners[1][0])
        corners[0] = (x, k * x + b)
    (xl, yl), (xr, yr) = corners
    ny, mid, half = near_y * h, (xl + xr) / 2, (xr - xl) / 2
    nl = sides[0][0] * ny + sides[0][1] if sides[0] else mid - spread * half
    nr = sides[1][0] * ny + sides[1][1] if sides[1] else mid + spread * half
    quad = np.float32([[xl, yl], [xr, yr], [nr, ny], [nl, ny]])
    matrix = cv2.getPerspectiveTransform(quad, np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]))
    return {'corners': quad.tolist(), 'matrix': matrix, 'robot': robot, 'notes': notes, 'surface': surface}


def to_table(matrix, x, y):
    """画面上一点（像素）-> 拉正后的桌面坐标 (u, v)，桌面范围 0~1。"""
    u, v = cv2.perspectiveTransform(np.float32([[[x, y]]]), matrix)[0, 0]
    return float(u), float(v)


def cells_off(u, v, cell):
    """(u, v) 离 SOP 格子的距离，单位是格；在格子里为 0。"""
    ci, ri = COLS.index(cell[0]), ROWS.index(cell[1])
    du = max(ci / 3 - u, 0, u - (ci + 1) / 3)
    dv = max(ri / 3 - v, 0, v - (ri + 1) / 3)
    return 3 * float(np.hypot(du, dv))


def object_text(field):
    """SOP 字段名去掉「在操作面位置」之类的尾巴，剩下物体描述。"""
    for tail in ('在操作面的位置', '在操作面位置', '的位置', '位置'):
        if field.endswith(tail):
            return field[:-len(tail)]
    return field


CONTENT = re.compile(r'(装有|装着|盛有|盛着|装满|放有|带有水?的?)[^的]*的')  # 「装有速溶咖啡粉的碗」里的内容物


def identity_text(field):
    """给模型复核用的物体描述：去掉内容物（看不出来，也不决定是哪个东西），保留颜色、材质、款式等。"""
    text = CONTENT.sub('', object_text(field))
    return text or object_text(field)


def crop_with_box(img, box):
    """候选框连同周围一圈裁下来，画上红框给模型看。"""
    from PIL import ImageDraw
    w, h = img.size
    x1, y1, x2, y2 = box
    pw, ph = (x2 - x1) * .6 + 20, (y2 - y1) * .6 + 20
    left, top = int(max(0, x1 - pw)), int(max(0, y1 - ph))
    crop = img.crop((left, top, int(min(w, x2 + pw)), int(min(h, y2 + ph))))
    ImageDraw.Draw(crop).rectangle([x1 - left, y1 - top, x2 - left, y2 - top], outline=(255, 0, 0), width=3)
    return crop


def same_object(a, b):
    """两个框是不是同一个物体：小框的大半落在大框里（同一块布、同一个托盘常有整体和局部两个框）。"""
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    return inter / (min(area(a), area(b)) + 1e-9) > .6


def candidates(m, ask, img, geo, field, en, max_candidates):
    """这个 SOP 物体的候选：[{'box', 'score', 'uv', 'status': 符合/不是该物体/桌外/没复核, 'on_robot'}]，同一物体的框只留分数高的。"""
    found = []
    for score, box in m.detect(img, [en], .15).get(en, []):  # 阈值放低，勺子、搅拌棒这类细长物体分数常不到 .25，多出来的交给 Qwen 筛
        if any(same_object(box, c['box']) for c in found):
            continue
        x1, y1, x2, y2 = box
        u, v = to_table(geo['matrix'], (x1 + x2) / 2, y2)
        inside = geo['robot'][int(max(0, y1)):int(y2), int(max(0, x1)):int(x2)]
        item = {'box': [round(x, 1) for x in box], 'score': round(score, 3), 'uv': [round(u, 3), round(v, 3)],
                'on_robot': bool(inside.size and inside.mean() > ROBOT_OVERLAP)}
        if not (-TABLE_MARGIN <= u <= 1 + TABLE_MARGIN and -TABLE_MARGIN <= v <= 1 + TABLE_MARGIN):
            item['status'] = '桌外'
        elif sum(c.get('status') == '待复核' for c in found) >= max_candidates:
            item['status'] = '没复核'  # 候选太多，后面的不再问模型
        else:
            item['status'] = '待复核'
        found.append(item)
    todo = [c for c in found if c['status'] == '待复核']
    if todo:  # 所有候选一次问完
        answer, _ = ask(VERIFY.format(obj=identity_text(field), en=en),
                        [(f'候选{i + 1}', crop_with_box(img, c['box'])) for i, c in enumerate(todo)], max_new_tokens=64)
        picked = answer.get('match') if isinstance(answer, dict) else None
        picked = {int(x) for x in picked if str(x).isdigit()} if isinstance(picked, list) else set()
        for i, c in enumerate(todo):
            c['status'] = '符合' if i + 1 in picked else '不是该物体'
    return found


def check(m, ask, img, diversity, names, near_y, spread, max_off, max_candidates):
    """返回 (几何信息, 物体结果列表)；找不到桌子返回 (None, None)。ask(prompt, images, max_new_tokens) 问 Qwen3-VL。"""
    geo = geometry(m, img, near_y, spread)
    if geo is None:
        return None, None
    div = {k: CELL_ALIAS.get(v, v) for k, v in diversity.items() if k not in SKIP_KEYS}
    entries = []
    for key, cell in div.items():
        n = names.get(key)
        en = n and (n['en'] if isinstance(n['en'], list) else [n['en']])
        if not n or len(en) != 1:
            entries.append({'field': key, 'sop_cell': cell, 'result': '不判',
                            'reason': '物体名没有翻译' if not n else '一个字段写了多个物体'})
            continue
        entry = {'field': key, 'name': en[0], 'sop_cell': cell}
        if n['flat']:
            entry['position'] = '扁平或大件物体，不判位置'
        elif len(cell) != 2 or cell[0] not in COLS or cell[1] not in ROWS:
            entry['position'] = 'SOP 格子不是九宫格写法，不判位置'
        entries.append(entry)
    same_name = Counter(e['name'] for e in entries if 'name' in e)
    for e in entries:
        if 'name' not in e:
            continue
        if same_name[e['name']] > 1:
            e.setdefault('position', 'SOP 里有同名物体，分不清谁是谁，不判位置和唯一性')
        e['candidates'] = candidates(m, ask, img, geo, e['field'], e['name'], max_candidates)
        matched = [c for c in e['candidates'] if c['status'] == '符合']
        e['matched'] = len(matched)
        if not matched:
            # 不判有没有：被挡住、叫法对不上时模型认不出，判缺失误报太多，只记一笔。
            # 也不拿和机械臂重叠的框凑数：试过，这类框多半是夹爪本身，误报 16 -> 25
            e['result'] = '没找到'
            continue
        best = matched[0]
        e['actual_uv'] = best['uv']
        e['box'] = best['box']
        if 'position' not in e:
            u, v = best['uv']
            col, row = int(np.clip(u * 3, 0, 2)), int(np.clip(v * 3, 0, 2))
            e['actual_cell'] = COLS[col] + ROWS[row]
            e['cells_off'] = round(cells_off(u, v, e['sop_cell']), 2)
        e['result'] = '位置不符' if e.get('cells_off', 0) > max_off else '通过'
        if len(matched) > 1 and same_name[e['name']] == 1:
            e['ambiguous'] = True
    return geo, entries


PALETTE = [(255, 60, 60), (60, 160, 255), (255, 200, 0), (200, 80, 255), (0, 220, 120), (255, 120, 200)]


def draw(img, geo, entries, lines, path, font=None):
    """复核图：九宫格、SOP 规定格子（各物体一种颜色）、实际框（实线）、其它符合描述的框（虚线感：细框）、机械臂紫色。"""
    from PIL import Image, ImageDraw, ImageFont
    size = 22
    try:
        f = ImageFont.truetype(font, size) if font else ImageFont.load_default()
    except OSError:
        f = ImageFont.load_default()
    arr = np.array(img).copy()
    robot = geo['robot']
    arr[robot] = (arr[robot] * .5 + np.array([255, 0, 255]) * .5).astype(np.uint8)
    im = Image.fromarray(arr).convert('RGBA')
    over = Image.new('RGBA', im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    inv = np.linalg.inv(geo['matrix'])

    def P(u, v):
        p = cv2.perspectiveTransform(np.float32([[[u, v]]]), inv)[0, 0]
        return float(p[0]), float(p[1])
    shown = [e for e in entries if 'name' in e]
    for i, e in enumerate(shown):
        c = PALETTE[i % len(PALETTE)]
        cell = e['sop_cell']
        if len(cell) == 2 and cell[0] in COLS and cell[1] in ROWS:
            ci, ri = COLS.index(cell[0]), ROWS.index(cell[1])
            d.polygon([P(ci / 3, ri / 3), P((ci + 1) / 3, ri / 3), P((ci + 1) / 3, (ri + 1) / 3), P(ci / 3, (ri + 1) / 3)],
                      fill=c + (70,), outline=c + (255,), width=3)
            cx, cy = P((ci + .5) / 3, (ri + .5) / 3)
            d.text((cx - 50, cy - 12 + 26 * (i % 2)), f'{i + 1}.SOP {object_text(e["field"])[:6]}', font=f,
                   fill=c + (255,), stroke_width=2, stroke_fill=(0, 0, 0, 255))
    for i in range(4):
        d.line([P(i / 3, 0), P(i / 3, 1)], fill=(255, 255, 0, 255), width=2)
        d.line([P(0, i / 3), P(1, i / 3)], fill=(255, 255, 0, 255), width=2)
    for i, e in enumerate(shown):
        c = PALETTE[i % len(PALETTE)]
        for cand in e.get('candidates', []):
            if cand['status'] == '符合' and cand['box'] != e.get('box'):
                d.rectangle(cand['box'], outline=c + (255,), width=2)
                d.text((cand['box'][0], cand['box'][3] + 2), f'{i + 1}.也符合', font=f, fill=c + (255,),
                       stroke_width=2, stroke_fill=(0, 0, 0, 255))
        if 'box' in e:
            x1, y1, x2, y2 = e['box']
            d.rectangle([x1, y1, x2, y2], outline=c + (255,), width=4)
            tag = f"实际{e['actual_cell']} 差{e['cells_off']}格" if 'cells_off' in e else '不判位置'
            d.text((x1, max(0, y1 - 26)), f'{i + 1}.{tag}', font=f, fill=c + (255,), stroke_width=2,
                   stroke_fill=(0, 0, 0, 255))
    im = Image.alpha_composite(im, over).convert('RGB')
    d = ImageDraw.Draw(im)
    for j, t in enumerate(lines):
        d.text((8, im.size[1] - (size + 6) * (len(lines) - j)), t, font=f, fill=(255, 255, 255), stroke_width=2,
               stroke_fill=(0, 0, 0))
    im.save(path, quality=88)


def summary_lines(entries):
    """复核图底部的文字说明，每个物体一行。"""
    out = []
    for i, e in enumerate(entries):
        text = f"{i + 1}.{object_text(e['field'])[:12]}  SOP {e['sop_cell']}  {e['result']}"
        if 'cells_off' in e:
            text += f"  实际{e['actual_cell']} 差{e['cells_off']}格"
        if e.get('ambiguous'):
            text += f"  符合描述的有{e['matched']}个"
        for key in ('position', 'reason'):
            if e.get(key):
                text += '  ' + e[key]
        dropped = Counter(c['status'] for c in e.get('candidates', []) if c['status'] != '符合')
        if dropped:
            text += '  排除:' + ','.join(f'{k}{v}' for k, v in dropped.items())
        out.append(text)
    return out
