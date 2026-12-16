"""Qwen 走 OpenAI 兼容接口：密钥检查、被内容审核拦下时拆半重问、用量统计；不发真实请求。"""
import json

import pytest
from PIL import Image

from edc.algorithms.task_value import vlm


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://example.invalid/v1')
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')


def reply(text, prompt_tokens=10, completion_tokens=2):
    return {'choices': [{'message': {'content': text}}],
            'usage': {'prompt_tokens': prompt_tokens, 'completion_tokens': completion_tokens}}, None


def test_unavailable_reports_missing_environment(monkeypatch, tmp_path):
    monkeypatch.delenv('OPENAI_BASE_URL', raising=False)
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    assert 'OPENAI_BASE_URL' in vlm.unavailable('api:qwen')
    assert '模型名' in vlm.unavailable('api:')
    assert '不存在' in vlm.unavailable(str(tmp_path / 'missing'))
    monkeypatch.setenv('OPENAI_BASE_URL', 'https://example.invalid/v1')
    monkeypatch.setenv('OPENAI_API_KEY', 'k')
    assert vlm.unavailable('api:qwen') is None


def test_api_answer_body_and_usage(monkeypatch, env):
    bodies = []
    def post(body):
        bodies.append(body)
        return reply('{"ok": true}')
    monkeypatch.setattr(vlm, '_post', post)
    since = len(vlm.CALLS)
    answer, raw = vlm.ask('api:qwen-test', 'prompt', [('head', Image.new('RGB', (8, 8)))], 64)
    assert answer == {'ok': True} and raw == '{"ok": true}'
    body = bodies[0]
    assert body['model'] == 'qwen-test' and body['enable_thinking'] is False and body['max_tokens'] == 64
    assert body['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/png;base64,')
    assert vlm.usage(since) == {'calls': 1, 'prompt_tokens': 10, 'completion_tokens': 2, 'blocked': 0, 'split_ok': 0}


def test_blocked_sheet_is_split_by_rows_and_retried(monkeypatch, env):
    sent = []
    def post(body):
        images = [p for p in body['messages'][0]['content'] if p['type'] == 'image_url']
        sent.append(len(images))
        return (None, 'blocked: data_inspection_failed') if len(sent) == 1 else reply('{"hand": "absent"}')
    monkeypatch.setattr(vlm, '_post', post)
    since = len(vlm.CALLS)
    sheet = Image.new('RGB', (40, 30))  # 3 行，每行 10 像素
    answer, _ = vlm.ask('api:q', 'p', [('head', sheet)], tile_height=10)
    assert answer == {'hand': 'absent'} and sent == [1, 2]
    assert vlm.usage(since)['blocked'] == 1 and vlm.usage(since)['split_ok'] == 1
    halves = vlm.split_rows([('head', sheet)], 10)
    assert [img.height for _, img in halves] == [20, 10] and 'part 1 of 2' in halves[0][0]


def test_still_blocked_returns_no_answer_and_network_failure_raises(monkeypatch, env):
    monkeypatch.setattr(vlm, '_post', lambda body: (None, 'blocked: data_inspection_failed'))
    answer, raw = vlm.ask('api:q', 'p', [('head', Image.new('RGB', (40, 30)))], tile_height=10)
    assert answer is None and '内容审核' in raw
    monkeypatch.setattr(vlm, '_post', lambda body: (None, 'HTTP 500 server error'))
    with pytest.raises(RuntimeError, match='接口调用失败'):
        vlm.ask('api:q', 'p', [])


def test_post_does_not_retry_blocked_or_bad_requests(monkeypatch, env):
    import io
    import urllib.error
    calls = []
    def urlopen(request, timeout):
        calls.append(json.loads(request.data))
        raise urllib.error.HTTPError(request.full_url, 400, 'bad', {}, io.BytesIO(b'{"code": "data_inspection_failed"}'))
    monkeypatch.setattr(vlm.urllib.request, 'urlopen', urlopen)
    reply_, error = vlm._post({'model': 'q'})
    assert reply_ is None and error.startswith('blocked') and len(calls) == 1
