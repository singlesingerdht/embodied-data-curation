"""Single, lightweight EDC entry point for V5 annotation verification."""

from edc.algorithms.contracts import resolve_parameters
from edc.algorithms.registry import AlgorithmSpec

from .inputs import manifest


class Algorithm:
    spec = AlgorithmSpec(
        id="S10_vision",
        version="5.0.0",
        name="动作标注与视频一致性",
        author="S10 contributors",
        category="data_quality",
        granularity="episode",
        description="Check existing FLORA annotations against certified multi-view windows. Offline planning by default.",
        dependencies=("av", "PIL", "requests"),
        input_descriptions=(
            "Explicit Head and wrist RGB channels, FLORA rows and per-segment clock certificates.",
        ),
        parameter_schema={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "manifest": {"type": "string", "default": "s10.json"},
                "mode": {"type": "string", "enum": ["offline", "live"], "default": "offline"},
                "allow_external_inference": {"type": "boolean", "default": False},
            },
        },
    )
    require_complete_assessment = True

    def preflight(self, episode, params):
        try:
            params = resolve_parameters(self.spec, params)
            if (params["mode"] == "live") != params["allow_external_inference"]:
                raise ValueError(
                    "Live mode requires explicit allow_external_inference=true. Offline requires false."
                )
            manifest(episode, params)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            return "missing_input", f"Invalid S10 input: {exc}"
        return "runnable", ""

    def input_bindings(self, episode, params):
        try:
            return manifest(episode, params)[2]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return []  # preflight retains the diagnostic

    def availability(self, episode, params):
        return {
            "availability": "partial",
            "scope": "candidate_windows",
            "reason": "仅规划，不发请求"
            if params["mode"] == "offline"
            else "仅核验有认证映射的候选，运行时检查凭据",
        }

    def run(self, context, params):
        params = resolve_parameters(self.spec, params)
        status, reason = self.preflight(context.episode, params)
        if status != "runnable":
            raise ValueError(reason)
        from .runtime import execute

        return execute(context, params)


plugin = Algorithm()
