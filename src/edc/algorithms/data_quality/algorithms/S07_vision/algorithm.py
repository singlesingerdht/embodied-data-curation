"""Optional EDC entry point. Discovery and recommendation never open the transport."""
from importlib.util import find_spec
import sys

from edc.algorithms.base import FAILED, NOT_APPLICABLE, Item, package
from edc.algorithms.contracts import resolve_parameters
from edc.algorithms.registry import AlgorithmSpec

from . import VERSION


def unavailable(status, reason):
    key = {"missing_input": "need", "needs_calibration": "need",
           "missing_dependency": "dependency_missing"}.get(status, "error")
    item = Item("S07_vision", NOT_APPLICABLE if key == "need" else FAILED, reason=reason)
    return package([item], reason, [dict(ir_unavailable={key: reason}, reasons=[reason],
                                         assessment_complete=False)])


class Vision:
    spec = AlgorithmSpec(
        id="S07_vision", name="S07_vision", version=VERSION,
        author="S07_vision contributors", category="data_quality", granularity="episode",
        description="从已有 FLORA 结果定位候选窗口，结合三视角图像与双臂物理证据复核操作异常。",
        dependencies=("av", "PIL", "mcap", "rosbags", "aiohttp", "zstandard", "lz4"),
        input_descriptions=(
            "ROS 2 单包 MCAP、metadata.yaml、已声明的头部视频和双臂物理通道、共同 clock。",
            "每段三路 MP4、Annotation、Dense、时间偏移和原始头部帧起点。仅显式授权后可外发。",
        ),
        parameter_schema={
            "type": "object", "additionalProperties": False,
            "properties": {
                "allow_external_inference": {"type": "boolean", "default": False,
                                             "description": "允许向外部服务发送采样图像与线索，可能产生费用。"},
                "skip": {"type": "boolean", "default": False},
            },
        },
    )

    def preflight(self, episode, params):
        if params.get("skip") or params.get("allow_external_inference") is not True:
            return "missing_input", "未启用外部推理。请显式选择算法并确认 allow_external_inference"
        if sys.version_info < (3, 11):
            return "missing_dependency", "S07_vision 需要 Python 3.11 或以上"
        missing = [name for name in self.spec.dependencies if find_spec(name) is None]
        if missing:
            return "missing_dependency", "缺少执行依赖 " + ", ".join(missing)
        try:
            from .dataset import bind, CalibrationError, InputError
            bind(episode)
        except ImportError:
            return "missing_dependency", "无法导入 S07_vision 执行依赖"
        except CalibrationError as exc:
            return "needs_calibration", str(exc)
        except InputError as exc:
            return "missing_input", str(exc)
        except Exception as exc:
            return "missing_input", f"请核对通道、ROS 2 单包索引与侧文件映射（{type(exc).__name__}）"
        return "runnable", ""

    def instances(self, episode, params):
        # Candidate-only screening never attests full-episode visual coverage.
        # Preflight availability and the frames actually observed are independent.
        return [dict(id="episode", params=params, scope={"assessment_scopes": []}, complete=False)]

    def availability(self, episode, params):
        return dict(availability="partial", scope="candidate_windows",
                    reason="只判别候选窗口的采样画面，推荐阶段不检查凭据或发送请求")

    def input_bindings(self, episode, params):
        if params.get("allow_external_inference") is not True or params.get("skip"):
            return []
        try:
            from .dataset import calibration, channels
            return channels(episode, calibration(episode)[0])
        except Exception:
            # preflight owns the diagnostic, including missing optional imports.
            return []

    def run(self, context, params):
        params = resolve_parameters(self.spec, params)
        status, reason = self.preflight(context.episode, params)
        if status != "runnable":
            return unavailable(status, reason)
        try:
            from .dataset import InputError
            from .workflow import execute
            return execute(context)
        except ImportError:
            return unavailable("missing_dependency", "请检查 S07_vision 执行依赖")
        except InputError as exc:
            return unavailable("missing_input", str(exc))
        except Exception as exc:
            return unavailable("processing_error", f"证据准备或推理处理失败（{type(exc).__name__}）")


plugin = Vision()
