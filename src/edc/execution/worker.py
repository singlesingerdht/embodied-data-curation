"""`edc batch --gpus` 的常驻进程：一直开着，逐条执行主进程发来的 `edc run` 参数，模型在进程里只加载一次。

协议：stdin 每行一个 JSON 参数列表（不含开头的 edc）；stdout 每行回一个 {"returncode", "output"}。
算法和第三方库往 stdout 打的东西都改道到 stderr，不会混进协议。
"""
import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout


def main():
    reply = os.fdopen(os.dup(1), 'w', encoding='utf-8')
    os.dup2(2, 1)  # C 扩展直接写 1 号描述符的输出也改道到 stderr
    from edc.execution.cli import main as edc
    for line in sys.stdin:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            try:
                code = edc(json.loads(line))
            except SystemExit as exc:  # 参数写错时 argparse 会退出
                code = exc.code if isinstance(exc.code, int) else 2
        reply.write(json.dumps({'returncode': code, 'output': out.getvalue()}, ensure_ascii=False) + '\n')
        reply.flush()


if __name__ == '__main__':
    main()
