"""价值算法共用的 Qwen 视觉语言模型调用（云端接口或本地权重）和 SOP 文本读取。

model 写 api:模型名 时走 OpenAI 兼容接口（地址和密钥读环境变量 OPENAI_BASE_URL、OPENAI_API_KEY，不用 GPU）；
写本地目录时加载 Qwen3-VL 权重，同一进程里只加载一次。
"""
import base64
from functools import lru_cache
import io
import json
import os
import re
import time
import urllib.error
import urllib.request

API_PREFIX = 'api:'
API_RETRIES = 5   # 网络错误、限流、服务端错误最多试几次
API_TIMEOUT = 180  # 秒
CALLS = []        # 本进程每次接口调用的 token 数和耗时，算法前后取差记进结果，用来算费用


def is_api(model):
    return str(model).startswith(API_PREFIX)


def unavailable(model):
    """模型用不了的原因；能用返回 None。供 preflight 判 missing_dependency。"""
    if is_api(model):
        if not str(model)[len(API_PREFIX):].strip():
            return 'api: 后面要写模型名，如 api:qwen4-35b-a3b'
        lacking = [k for k in ('OPENAI_BASE_URL', 'OPENAI_API_KEY') if not os.environ.get(k)]
        return '没有设置环境变量 ' + '、'.join(lacking) if lacking else None
    from pathlib import Path
    if not Path(model).is_dir():
        return f'模型目录不存在：{model}'
    try:
        import torch, transformers  # noqa: F401
    except ImportError as exc:
        return str(exc)
    return None


def usage(since):
    """CALLS[since:] 的合计：调用次数、输入/输出 token、被内容审核拦下几次、拆半后救回几次。"""
    rows = CALLS[since:]
    return {'calls': len(rows), 'prompt_tokens': sum(r.get('prompt_tokens', 0) for r in rows),
            'completion_tokens': sum(r.get('completion_tokens', 0) for r in rows),
            'blocked': sum(bool(r.get('blocked')) for r in rows),
            'split_ok': sum(bool(r.get('split')) and not r.get('blocked') for r in rows)}


@lru_cache(maxsize=2)
def load(path):
    import torch
    from transformers import AutoProcessor, Qwen3VLForConditionalGeneration
    processor = AutoProcessor.from_pretrained(path, local_files_only=True)
    model = Qwen3VLForConditionalGeneration.from_pretrained(
        path, dtype=torch.bfloat16, device_map='auto', local_files_only=True).eval()
    return processor, model


def parse_json(text):
    """回答里的第一个 JSON 对象；没有或解析不了返回 None。"""
    match = re.search(r'\{.*\}', text, re.S)
    try:
        value = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def ask(path, prompt, images=(), max_new_tokens=1024, *, tile_height=None):
    """images 是 [(说明文字, PIL 图)]。返回 (解析出的 JSON 或 None, 原始回答)；格式不对时再问一次。
    tile_height：图是按行拼的拼图时每行的高度，走接口被内容审核拦下就按行切成上下两半再问。"""
    if is_api(path):
        return _api_ask(path[len(API_PREFIX):], prompt, images, max_new_tokens, tile_height)
    import torch
    processor, model = load(path)
    content = [part for label, image in images
               for part in ({'type': 'text', 'text': label}, {'type': 'image', 'image': image})]
    for attempt in range(2):
        text = prompt if not attempt else prompt + '\nReturn exactly one complete JSON object and nothing else.'
        inputs = processor.apply_chat_template(
            [{'role': 'user', 'content': content + [{'type': 'text', 'text': text}]}], tokenize=True,
            add_generation_prompt=True, return_dict=True, return_tensors='pt').to(model.device)
        with torch.inference_mode():
            output = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        raw = processor.batch_decode(output[:, inputs.input_ids.shape[1]:], skip_special_tokens=True)[0]
        parsed = parse_json(raw)
        if parsed is not None:
            return parsed, raw
    return None, raw


def _data_url(image):
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')  # 无损，和本地模型看到的像素一致
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


def split_rows(images, tile_height):
    """每张拼图按行切成上下两半（拼图按时间从左到右、从上到下排，上半是前半段）；只有一行或高度对不上的不切。"""
    out = []
    for label, image in images:
        rows = image.height // tile_height
        if rows < 2 or image.height % tile_height:
            out.append((label, image))
            continue
        cut = (rows + 1) // 2 * tile_height
        out.append((label + ' (part 1 of 2, earlier tiles)', image.crop((0, 0, image.width, cut))))
        out.append((label + ' (part 2 of 2, later tiles)', image.crop((0, cut, image.width, image.height))))
    return out


def _post(body):
    """发一次请求。返回 (响应 JSON, None) 或 (None, 错误说明)；错误说明以 blocked 开头表示被内容审核拦下。"""
    url = os.environ['OPENAI_BASE_URL'].rstrip('/') + '/chat/completions'
    data = json.dumps(body).encode()
    error = ''
    for tries in range(API_RETRIES):
        request = urllib.request.Request(url, data=data, method='POST', headers={
            'Content-Type': 'application/json', 'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']})
        try:
            with urllib.request.urlopen(request, timeout=API_TIMEOUT) as response:
                return json.loads(response.read()), None
        except urllib.error.HTTPError as exc:
            text = exc.read().decode(errors='replace')[:300]
            if 'data_inspection_failed' in text:  # 同一张图每次结果都一样，重试没用
                return None, 'blocked: ' + text
            error = f'HTTP {exc.code} {text}'
            if exc.code in (400, 401, 403, 404):  # 请求本身有问题，重试也一样
                break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            error = repr(exc)
        time.sleep(2 ** tries)
    return None, error


class Blocked(Exception):
    """内容审核拦下了这次请求（同样的图每次结果都一样，重试没用）。"""


def _api_call(name, text, images, max_new_tokens, **note):
    """问一次接口，返回回答文字；被内容审核拦下抛 Blocked，其他失败（重试后仍不行）抛 RuntimeError。"""
    content = [part for label, image in images
               for part in ({'type': 'text', 'text': label}, {'type': 'image_url', 'image_url': {'url': _data_url(image)}})]
    body = {'model': name, 'messages': [{'role': 'user', 'content': content + [{'type': 'text', 'text': text}]}],
            'max_tokens': max_new_tokens, 'temperature': 0,
            'enable_thinking': False}  # 百炼的 Qwen 默认先思考，慢且贵，这里只要直接答 JSON
    start = time.time()
    reply, error = _post(body)
    row = {'seconds': round(time.time() - start, 3), 'images': len(images), **note}
    if reply is None:
        blocked = error.startswith('blocked')
        CALLS.append({**row, 'blocked': blocked, 'error': error})
        raise (Blocked if blocked else RuntimeError)(f'模型接口调用失败：{error}')
    used = reply.get('usage') or {}
    CALLS.append({**row, 'prompt_tokens': used.get('prompt_tokens', 0), 'completion_tokens': used.get('completion_tokens', 0)})
    return reply['choices'][0]['message'].get('content') or ''


def _api_ask(name, prompt, images, max_new_tokens, tile_height):
    raw = ''
    for attempt in range(2):
        text = prompt if not attempt else prompt + '\nReturn exactly one complete JSON object and nothing else.'
        try:
            raw = _api_call(name, text, images, max_new_tokens)
        except Blocked as exc:
            halves = split_rows(images, tile_height) if tile_height else images
            if len(halves) == len(images):
                return None, f'内容审核拦截：{exc}'
            try:
                raw = _api_call(name, text, halves, max_new_tokens, split=True)
            except Blocked as again:  # 拆了还被拦：当作模型没答出，由算法按"需要人看"处理
                return None, f'内容审核拦截：{again}'
        parsed = parse_json(raw)
        if parsed is not None:
            return parsed, raw
    return None, raw


@lru_cache(maxsize=64)
def sop_text(path, topic):
    """MCAP 里某个 std_msgs/String 话题的第一条有效文字（采集 SOP，如 /instruction_data、/diversity_data）；
    'drop' 是占位消息，跳过。没有这个话题或不是 MCAP 返回 None。"""
    if not str(path).endswith('.mcap'):
        return None
    from mcap.reader import make_reader
    from rosbags.typesys import Stores, get_typestore
    store = get_typestore(Stores.ROS2_HUMBLE)
    with open(path, 'rb') as stream:
        for schema, _, message in make_reader(stream).iter_messages(topics=[topic]):
            text = store.deserialize_cdr(message.data, schema.name).data.strip()
            if text and text != 'drop':
                return text
    return None
