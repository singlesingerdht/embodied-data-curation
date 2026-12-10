"""edc 命令行。

用户用：  edc channels <数据>                          数据里有什么（机器人 yaml 里要写的名字）
          edc robot check --robot R --data D           机器人 yaml 和数据对不对得上
          edc robot urdf --urdf U [--base B --tip T]   列出 URDF 里的名字（用来写 yaml 的 urdf 段）
          edc robot urdf --robot R --data D [D2]       用两条录好的数据核对 yaml 的 urdf 段
          edc batch <数据>... --robot R                跑全部质检算法，出一份 HTML 报告
          edc regenerate <报告> --output O             按质检报告筛选数据，重新生成数据集
开发用：  edc algorithms                               已登记的算法（内置和插件）
          edc run <数据> --robot R --output O          一个数据源，完整输出文件夹（edc batch 内部用它）
          edc workflow check / run                     多阶段工作流（质检、编辑、估值、增强）：校验、运行
"""
import argparse
import json
import sys

# Default shortest episode (user decision 2026-10-30); the robot yaml's data.min_duration_s overrides it.
CLI_MIN_DURATION_S = 3.0


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def robot_path(name):
    from edc.execution.batch import resolve_robot
    return resolve_robot(name)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='edc', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    env = sub.add_parser('env', help='Plan, install and check isolated model workers').add_subparsers(dest='action', required=True)
    env.add_parser('list', help='Show optional worker profiles and components')
    for action in ('plan', 'create'):
        p = env.add_parser(action, help='Show requirements' if action == 'plan' else 'Install into a new isolated environment')
        p.add_argument('profile', choices=['vision', 'openpi'])
        p.add_argument('--with', dest='components', action='append', required=True)
        if action == 'create':
            p.add_argument('--venv', required=True)
            p.add_argument('--python', required=True, help='Base interpreter for this profile')
            p.add_argument('--edc-wheel', required=True, help='Wheel matching this EDC installation')
            p.add_argument('--source', action='append', default=[], help='NAME=/path/source.whl, as listed by env plan')
    p = env.add_parser('check', help='Check installation consistency; does not run a model')
    p.add_argument('--venv', required=True)
    p.add_argument('--imports', action='store_true', help='Also import selected model libraries without loading weights')
    p = sub.add_parser('channels', help='List what the reader finds in the data')
    p.add_argument('data')
    robot = sub.add_parser('robot', help='Check a robot yaml or a URDF').add_subparsers(dest='action', required=True)
    p = robot.add_parser('check', help='Read every channel the robot yaml declares from one episode')
    p.add_argument('--robot', required=True, help='机器人 yaml 的路径，如 configs/robots/x1pro.yaml')
    p.add_argument('--data', required=True)
    p = robot.add_parser('urdf', help='List a URDF (--urdf), or verify the urdf part of a robot yaml (--robot --data)')
    p.add_argument('--urdf', help='URDF file to list')
    p.add_argument('--base', help='With --urdf: start link; prints the moving joints from it to --tip')
    p.add_argument('--tip', help='With --urdf: end link')
    p.add_argument('--robot', help='机器人 yaml 的路径，核对它的 urdf 段')
    p.add_argument('--data', nargs='+', help='两条数据（第一条求坐标系，第二条验证）；一个文件里有多条数据时写一个就够')
    p.add_argument('--arm', action='append', help='Only these arms (default: every arm with urdf)')
    p = sub.add_parser('batch', help='Run all algorithms on every episode under the inputs, in parallel, into one HTML report')
    p.add_argument('inputs', nargs='+', help='Folders (searched recursively) or single files')
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--robot', help='机器人 yaml 的路径，如 configs/robots/x1pro.yaml')
    group.add_argument('--profile', help='Robot yaml path')
    p.add_argument('--jobs', type=int, help='Episodes run at the same time (default: 16; 1 when GPU checks run)')
    p.add_argument('--gpus', type=lambda s: [g.strip() for g in s.split(',')],
                   help='Comma-separated CUDA devices for resident batch workers, e.g. 0,1')
    p.add_argument('--per-gpu', type=int, default=1, help='Resident workers per GPU (default: 1)')
    p.add_argument('--algorithm', action='append', help='Only these algorithms')
    p.add_argument('--output', help='Report file (default: <robot>_report_<time>.html)')
    p.add_argument('--keep', help='Keep the full run output of every episode under this new folder')
    p.add_argument('--tmp', help='Where temporary run folders go (default: system temp)')
    sub.add_parser('algorithms', help='List registered algorithms and their categories')
    p = sub.add_parser('run', help='One source, full output folder')
    p.add_argument('input')
    group = p.add_mutually_exclusive_group()
    group.add_argument('--profile')
    group.add_argument('--robot')
    p.add_argument('--output', required=True)
    p.add_argument('--algorithm', action='append', help='Only these algorithms')
    p.add_argument('--params', help='JSON/YAML mapping algorithm IDs to parameters; overrides robot check parameters')
    episodes = p.add_mutually_exclusive_group()
    episodes.add_argument('--episode', type=int, help='Only the k-th episode (0-based) found in the input')
    episodes.add_argument('--episode-id', action='append', help='Select an exact stable episode ID; repeat for multiple episodes')
    p.add_argument('--backend', choices=['auto', 'official', 'compat'], default='auto')
    p.add_argument('--no-html', action='store_true', help='Skip HTML generation; keep JSON results and evidence')
    p = sub.add_parser('regenerate', help='根据质检 JSON 报告筛选并重生成数据集（复制或软链接）')
    p.add_argument('report', help='edc batch 写出的 JSON 报告')
    p.add_argument('--output', required=True, help='新数据集目录（必须为空或不存在）')
    p.add_argument('--mode', choices=['copy', 'link'], default='copy',
                   help='copy=复制（可独立使用）；link=软链接（依赖源数据持续存在）')
    p.add_argument('--include', help='要选择的状态，逗号分隔（默认 keep；可显式选其它状态，原结论保留）')
    p.add_argument('--profile', help='解析 episode 身份/selector 用的机器人 yaml（可选）')
    p.add_argument('--preview', action='store_true', help='只展示选择数量、源路径、目标路径和操作方式，不写入')
    workflow = sub.add_parser('workflow', help='Run data_quality, task_value, editing and augmentation stages').add_subparsers(dest='action', required=True)
    p = workflow.add_parser('check', help='Validate stage order, methods and mandatory quality rechecks')
    p.add_argument('config')
    p = workflow.add_parser('run', help='Execute configured stages and save release decisions')
    p.add_argument('config')
    p.add_argument('--output', required=True)
    p.add_argument('--resume', action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.command == 'env':
            from edc.environments import manager
            if args.action == 'list':
                emit(manager.profiles())
            elif args.action == 'plan':
                emit(manager.plan(args.profile, args.components))
            elif args.action == 'create':
                emit(manager.create(args.profile, args.components, target=args.venv,
                     python=args.python, edc_wheel=args.edc_wheel, sources=args.source))
            else:
                result = manager.check(args.venv, imports=args.imports)
                emit(result)
                return 0 if result['ok'] else 1
        elif args.command == 'channels':
            from edc.robots.yaml_check import list_channels
            list_channels(args.data)
        elif args.command == 'robot' and args.action == 'check':
            from edc.robots.yaml_check import check_yaml
            return 1 if check_yaml(robot_path(args.robot), args.data) else 0
        elif args.command == 'robot' and args.action == 'urdf':
            from edc.robots.urdf_check import list_urdf, verify
            if args.urdf and not args.robot:
                if bool(args.base) != bool(args.tip):
                    parser.error('--base 和 --tip 要一起写')
                return list_urdf(args.urdf, args.base, args.tip)
            if not (args.robot and args.data) or args.urdf:
                parser.error('写 --urdf 文件（查名字），或写 --robot 机型 --data 数据（核对 yaml 里的 urdf）')
            result = verify(robot_path(args.robot), args.data, args.arm)
            return 0 if result and all(r.get('verdict') != 'mismatch' for r in result.values()) else 1
        elif args.command == 'batch':
            from edc.execution.batch import run_batch
            result = run_batch(args.inputs, profile=args.profile, robot=args.robot,
                               jobs=args.jobs, output=args.output, keep=args.keep, tmp=args.tmp,
                               algorithm_ids=args.algorithm, gpus=args.gpus, per_gpu=args.per_gpu)
            return 1 if result['failed'] else 0
        elif args.command == 'algorithms':
            from edc.algorithms.registry import algorithms
            for spec in (p.spec for p in algorithms().plugins.values()):
                print(f'{spec.id:24} {spec.version:8} {spec.category:14} {spec.name}')
        elif args.command == 'run':
            return run_one(args)
        elif args.command == 'regenerate':
            from edc.data.regenerate import regenerate
            include = tuple(x.strip() for x in args.include.split(',')) if args.include else ('keep',)
            result = regenerate(args.report, args.output, mode=args.mode, include=include,
                                profile=args.profile, dry_run=args.preview,
                                log=lambda text: print(text, flush=True))
            return 1 if result.get('failed') else 0
        elif args.command == 'workflow':
            if args.action == 'check':
                from edc.workflows.validation import validate_workflow
                emit(validate_workflow(args.config))
                return 0
            from edc.workflows.engine import run_workflow
            result = run_workflow(args.config, args.output, resume=args.resume)
            emit(result)
            return 0 if result['delivery_status'] == 'ready' else 1
        return 0
    except Exception as exc:
        print(f'edc: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 2


def run_one(args):
    from edc.data.ir.canonical import open_dataset
    from edc.execution.runner import run
    from edc.execution.batch import robot_settings
    from edc.algorithms.data_quality.adapters import cpu
    profile = robot_path(args.robot) if args.robot else args.profile
    params = robot_settings(profile)[0] if profile else {}
    if args.algorithm:
        selected_ids = set(args.algorithm)
    else:
        from edc.algorithms.registry import algorithms
        selected_ids = {k for k, p in algorithms().plugins.items() if 'quality_cpu' in p.spec.presets}
    params = {k: v for k, v in params.items() if k in selected_ids}
    if args.params:
        from pathlib import Path
        import yaml
        overrides = yaml.safe_load(Path(args.params).read_text(encoding='utf-8'))
        if not isinstance(overrides, dict) or any(not isinstance(k, str) or not isinstance(v, dict)
                                                 for k, v in overrides.items()):
            raise ValueError('--params must map algorithm IDs to parameter objects')
        if args.algorithm and set(overrides) - set(args.algorithm):
            raise ValueError('--params contains an algorithm not selected by --algorithm')
        params = {**params, **{k: {**params.get(k, {}), **v} for k, v in overrides.items()}}
    with open_dataset(args.input, profile=profile, backend=args.backend) as dataset:
        if args.episode_id:
            selected = set(args.episode_id)
            episodes = list(dataset.iter_episodes())
            if len(selected) != len(args.episode_id) or selected - {e.id for e in episodes}:
                raise ValueError('--episode-id must contain unique IDs present in the dataset')
            dataset._episodes = [e for e in episodes if e.id in selected]
        if args.episode is not None:
            episodes = list(dataset.iter_episodes())
            if not 0 <= args.episode < len(episodes):
                raise ValueError(f'--episode {args.episode}: only {len(episodes)} episodes')
            dataset._episodes = [episodes[args.episode]]
        saved, cpu.DEFAULT_MIN_DURATION_S = cpu.DEFAULT_MIN_DURATION_S, CLI_MIN_DURATION_S
        try:
            result = run(dataset, output=args.output, algorithm_ids=args.algorithm, params=params or None,
                         html_report=not args.no_html)
        finally:
            cpu.DEFAULT_MIN_DURATION_S = saved
    emit(result)
    return 1 if result['status_counts'].get('processing_error') else 0


if __name__ == '__main__':
    raise SystemExit(main())
