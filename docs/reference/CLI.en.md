# Command-Line Reference

[Home](../../README.md) · [简体中文](CLI.md) · [How-to guides](../how-to/index.en.md)

Commands and common options are listed below. The installed `edc <command> --help` and source code are authoritative; follow the linked guides for procedures.

## Commands

| Command | Purpose | Guide |
|---|---|---|
| `edc channels <data>` | List channels found by the reader | [Data and Robot Configuration](../how-to/DATA_AND_ROBOT.md) |
| `edc robot check --robot <yaml> --data <data>` | Verify that fields declared in robot YAML can be read | [Data and Robot Configuration](../how-to/DATA_AND_ROBOT.md) |
| `edc robot urdf --urdf <file>` | List URDF chains and joints | [Data and Robot Configuration](../how-to/DATA_AND_ROBOT.md#urdf) |
| `edc robot urdf --robot <yaml> --data <data1> [data2]` | Check joint directions and coordinate frames in the YAML's URDF section | [Data and Robot Configuration](../how-to/DATA_AND_ROBOT.md#urdf) |
| `edc batch <inputs...> --robot <yaml>` | Run the registered quality suite on each episode and generate one HTML report | [Run Algorithms](../how-to/RUN_AND_SELECT.md) |
| `edc run <data> --output <directory>` | Run on one input with a complete output directory; optionally select algorithms | [Run Algorithms](../how-to/RUN_AND_SELECT.md) |
| `edc algorithms` | List registered algorithms and categories, both built-in and installed | [Run Algorithms](../how-to/RUN_AND_SELECT.md) |
| `edc regenerate <report.json> --output <directory>` | Copy or link selected data using a batch report | [Select and export data from a report](../how-to/SELECTION.en.md) |
| `edc workflow check <config>` | Validate stage order, methods, and mandatory rechecks | — |
| `edc workflow run <config> --output <directory>` | Execute configured stages and save the release decision | — |

## Common options

### `edc batch`

```bash
edc batch <inputs...> (--robot <yaml> | --profile <yaml>) \
  [--jobs <N> | --gpus <0,1,...> [--per-gpu <N>]] [--algorithm <id> ...] [--output <report.html>] [--keep <directory>] [--tmp <directory>]
```

| Option | Description |
|---|---|
| `--robot` / `--profile` | Robot configuration; exactly one is required |
| `--jobs` | Concurrent episodes; default 16 for CPU checks, 1 when configured GPU checks run; mutually exclusive with `--gpus` |
| `--gpus` | Comma-separated CUDA device identifiers; one resident process per device by default, with model caches reused between episodes |
| `--per-gpu` | Resident processes per device; requires `--gpus` when changed from the default 1; each process loads its own models |
| `--algorithm` | Run only these algorithms; repeatable and supported with both CPU and GPU workers |
| `--output` | Report file; generated from robot name and time when omitted |
| `--keep` | Save complete outputs and evidence for each episode; the directory must be new |
| `--tmp` | Temporary directory; defaults to the system temporary directory |

Without `--algorithm`, batch selects the default CPU quality checks and configured episode-level task-value checks whose model paths are available as non-placeholder settings. `EDC_MODEL_DIR` can resolve model paths in robot configuration. `--gpus` changes scheduling, not algorithm selection or report decisions. A worker exits after 200 episodes and is replaced; a crashed worker fails its current episode, then a new worker handles subsequent episodes. Logs are saved under `--keep`, `--tmp`, or the system temporary directory.

```bash
edc batch <inputs...> --robot <yaml> --algorithm Hand_Intervention --gpus 0,1 --keep <new-output-directory>
```

Only models cached inside the resident process are reused; algorithms configured with a separate model interpreter keep their own execution lifecycle.

### `edc run`

```bash
edc run <data> [--robot <yaml> | --profile <yaml>] --output <directory> \
  [--algorithm <algorithm_id> ...] [--episode <K>] [--backend auto|official|compat] [--no-html]
```

| Option | Description |
|---|---|
| `--algorithm` | Run only the specified algorithm; repeatable, preserving command-line order |
| `--episode` | Run only episode K in the input, indexed from 0 |
| `--backend` | Reader backend; default `auto` |
| `--no-html` | Skip the per-run HTML report; retain JSON and evidence |

Without `--algorithm`, the command attempts fully and partially runnable quality methods and records why other methods cannot run.

### `edc regenerate`

See [select and export data from a report](../how-to/SELECTION.en.md) for all options, selection conditions, and exit codes.

### `edc workflow`

```bash
edc workflow check <workflow.yaml>
edc workflow run <workflow.yaml> --output <directory> [--resume]
```

`check` validates configuration only; `run` executes stages. `--resume` resumes from saved state.

## Environment variables

| Variable | Purpose |
|---|---|
| `EDC_MODEL_DIR` | Model root used to resolve placeholders in robot algorithm settings |
| `XDG_CACHE_HOME` | Optional cache root; model fingerprint records use `edc/model-hashes-v1` below it (default `~/.cache`) |
| `EDC_PLUGINS` | Plugin folders to run directly, separated by the platform path separator (`:` on Linux/macOS); affects only the current command |

Example:

```bash
EDC_PLUGINS=examples/plugins/algorithm/joint_jump edc algorithms
```

## Exit codes

| Condition | Exit code |
|---|---|
| Command completes; `run` has no processing errors; `workflow run` has `delivery_status: ready` | 0 |
| `batch` has a failed episode; `run` has a `processing_error`; `workflow run` is not `ready`; a `robot` check finds a mismatch or fails | 1 |
| Uncaught exception or argument error; invalid output directory or report for `regenerate` | 2 (see [selection and export](../how-to/SELECTION.en.md) for complete `regenerate` rules) |

Exit code 0 indicates command completion. Individual report judgments describe data quality.

## Known limitations

- There is no standalone recommendation CLI or `edc config export` command.

## edc env

`edc env list`, `edc env plan`, `edc env create`, `edc env check`: [Model environments](MODEL_ENVIRONMENTS.md).

## Exact selection and algorithm parameters

`edc run` accepts repeated `--episode-id ID` values for stable-ID selection, mutually exclusive with ordinal `--episode`. `--params FILE` reads a JSON/YAML algorithm-ID-to-parameters mapping and overrides same-named robot checks values while retaining other parameters. It rejects algorithms not selected by `--algorithm`. Effective parameters are saved with the run.

[PI05 RoboDrop example](POLICY_VALUE.md)
