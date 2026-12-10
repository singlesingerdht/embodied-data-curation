import json
import subprocess
import sys
import pytest

from edc.execution import batch

FAKE = '''
import json, os, sys
for line in sys.stdin:
    args = json.loads(line)
    if args == ['crash']:
        os._exit(9)
    print(json.dumps({'returncode': 0, 'output': f"{os.getpid()} {os.environ['CUDA_VISIBLE_DEVICES']} {args[0]}"}), flush=True)
'''


def fake_workers(tmp_path, gpus, per_gpu=1, recycle=100):
    script = tmp_path / 'fake_worker.py'
    script.write_text(FAKE)
    return batch.Workers(gpus, per_gpu, tmp_path, command=[sys.executable, str(script)], recycle=recycle)


def test_worker_stays_up_and_pins_its_gpu(tmp_path):
    workers = fake_workers(tmp_path, ['3'])
    try:
        first, second = workers.run(['a']), workers.run(['b'])
    finally:
        workers.close()
    assert first.returncode == second.returncode == 0
    assert first.stdout.split()[:2] == second.stdout.split()[:2]  # 同一个进程，同一张卡
    assert first.stdout.split()[1] == '3' and second.stdout.endswith(' b')


def test_crashed_worker_fails_only_its_episode_and_is_replaced(tmp_path):
    workers = fake_workers(tmp_path, ['0'])
    try:
        before, crashed, after = workers.run(['a']), workers.run(['crash']), workers.run(['b'])
    finally:
        workers.close()
    assert crashed.returncode != 0 and '常驻进程意外退出' in crashed.stdout
    assert after.returncode == 0 and after.stdout.split()[0] != before.stdout.split()[0]


def test_worker_is_recycled_after_limit(tmp_path):
    workers = fake_workers(tmp_path, ['0'], recycle=2)
    try:
        pids = [workers.run([str(i)]).stdout.split()[0] for i in range(3)]
    finally:
        workers.close()
    assert pids[0] == pids[1] != pids[2]


def test_check_one_can_use_workers(tmp_path):
    source = tmp_path / 'a.mcap'
    source.write_bytes(b'x')
    seen = []

    def execute(args):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, '')
    row = batch.check_one((source, None), 'robot.yaml', None, tmp_path,
                          ['Video_Integrity'], execute=execute)
    assert seen[0][-2:] == ['--algorithm', 'Video_Integrity']
    assert seen and seen[0][:2] == ['run', str(source)] and row['decision'] == 'failed'  # 假 run 没写结果


def test_real_worker_keeps_protocol_clean():
    proc = subprocess.Popen([sys.executable, '-m', 'edc.execution.worker'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    out, _ = proc.communicate(json.dumps(['algorithms']) + '\n' + json.dumps(['no-such-command']) + '\n', timeout=120)
    replies = [json.loads(line) for line in out.splitlines()]
    assert [r['returncode'] for r in replies] == [0, 2]
    assert 'Hand_Intervention' in replies[0]['output']


def test_invalid_worker_reply_fails_one_episode_and_restarts(tmp_path):
    script = tmp_path / 'bad_reply.py'
    script.write_text(FAKE.replace("    if args == ['crash']:",
                                  "    if args == ['bad']:\n        print('{}', flush=True)\n        continue\n    if args == ['crash']:"))
    workers = batch.Workers(['0'], 1, tmp_path, command=[sys.executable, str(script)])
    try:
        before, bad, after = workers.run(['a']), workers.run(['bad']), workers.run(['b'])
    finally:
        workers.close()
    assert bad.returncode != 0
    assert after.returncode == 0 and before.stdout.split()[0] != after.stdout.split()[0]


@pytest.mark.parametrize('options', [
    {'gpus': []}, {'gpus': ['']}, {'gpus': ['0', '0']}, {'gpus': ['0'], 'jobs': 1},
    {'gpus': ['0'], 'per_gpu': 0}, {'per_gpu': 2}, {'jobs': 0},
])
def test_invalid_scheduling_fails_before_touching_inputs(options):
    with pytest.raises(ValueError):
        batch.run_batch([], profile='does-not-exist.yaml', **options)


@pytest.mark.parametrize('explicit', [None, ['Video_Integrity']])
def test_resident_batch_retains_algorithm_selection_and_task_results(tmp_path, monkeypatch, explicit):
    profile = tmp_path / 'robot.yaml'; profile.write_text('synthetic')
    source = tmp_path / 'episode.mcap'; source.write_bytes(b'fixture')
    seen, closed = [], []
    auto = ['Structure_Check', 'Hand_Intervention']
    monkeypatch.setattr(batch, 'robot_settings', lambda _: ({'Hand_Intervention': {}}, {}))
    monkeypatch.setattr(batch, 'sign', lambda _: None)
    monkeypatch.setattr(batch, 'find_items', lambda *_: [(source, None)])
    monkeypatch.setattr(batch, '_default_batch_algorithms', lambda _: auto)
    class Pool:
        def __init__(self, *args): pass
        def __len__(self): return 2
        def run(self, args):
            seen.append(args)
            return subprocess.CompletedProcess(args, 0, '')
        def close(self): closed.append(True)
    monkeypatch.setattr(batch, 'Workers', Pool)
    monkeypatch.setattr(batch, 'summarize', lambda _: {
        'decision': 'review', 'algos': {},
        'task_value': {'Hand_Intervention': {'decision': 'review', 'verdict': 'NEEDS_REVIEW'}},
    })
    monkeypatch.setattr(batch, 'page', lambda results, info: '<html>synthetic report</html>')
    output = tmp_path / 'report.html'
    result = batch.run_batch([source], profile=profile, gpus=['0', '1'], algorithm_ids=explicit,
                             output=output, log=lambda _: None)
    selected = [seen[0][i+1] for i, value in enumerate(seen[0]) if value == '--algorithm']
    assert selected == (explicit or auto)
    report = json.loads(output.with_suffix('.json').read_text())
    assert report['info']['jobs'] == 2 and report['results'][0]['decision'] == 'review'
    assert report['results'][0]['task_value']['Hand_Intervention']['verdict'] == 'NEEDS_REVIEW'
    assert result['failed'] == 0 and closed == [True]
