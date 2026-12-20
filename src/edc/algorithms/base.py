"""所有质检算法统一的结果格式，以及新算法的基类。

每个算法看一条 episode，每查一个对象（一条手臂、一个相机、一个字段）返回一个 Item。
查了的 Item 带四种结论之一；没法查的 Item 写明原因。
整条 episode 的结论只由各项结论决定，所有算法同一套规则。
"""
from dataclasses import dataclass, field, asdict

from edc.execution.completeness import frame_coverage_complete

PASS, REVIEW, SALVAGE, EXCLUDE = 'PASS', 'REVIEW', 'SALVAGE', 'EXCLUDE'
VERDICTS = {PASS: '通过', REVIEW: '复核', SALVAGE: '可救', EXCLUDE: '排除'}
# Why an item has no verdict.
CHECKED, NOT_APPLICABLE, FAILED = 'checked', 'not_applicable', 'failed'
STATUSES = {CHECKED: '已检查', NOT_APPLICABLE: '不适用', FAILED: '没跑完'}
WORST_FIRST = [EXCLUDE, SALVAGE, FAILED, REVIEW, PASS, NOT_APPLICABLE]


@dataclass
class Item:
    """One checked thing. `verdict` is set exactly when `status` is checked; anything but PASS says why."""
    target: str                     # what was checked, e.g. '左臂', 'rgb/head', 'joint/arm/left/feedback.position'
    status: str = CHECKED
    verdict: str = None             # PASS / REVIEW / SALVAGE / EXCLUDE
    reason: str = ''                # one readable sentence: what was found, or why it was not checked
    remedy: str = ''                # SALVAGE: how the data can be repaired
    evidence: list = field(default_factory=list)   # e.g. [{'time_s': 12.4, 'duration_s': 0.7}]
    metrics: dict = field(default_factory=dict)    # numbers behind the verdict

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f'Unknown status {self.status}')
        if (self.status == CHECKED) != (self.verdict in VERDICTS):
            raise ValueError('A checked item needs one of PASS/REVIEW/SALVAGE/EXCLUDE; an unchecked one none')
        if self.verdict == SALVAGE and not self.remedy:
            raise ValueError('SALVAGE needs a remedy')
        if self.level != PASS and not str(self.reason or '').strip():
            raise ValueError(f'{self.level} needs a reason')

    @property
    def level(self):
        return self.verdict if self.status == CHECKED else self.status


@dataclass
class AlgorithmResult:
    algorithm: str
    items: list
    note: str = ''                  # short text for the report cell
    frame_coverage: dict | None = None  # derived by the framework, never from Item.evidence

    @property
    def level(self):
        """Worst item: EXCLUDE, SALVAGE, failed, REVIEW, PASS, not_applicable."""
        levels = [i.level for i in self.items] or [FAILED]
        return min(levels, key=WORST_FIRST.index)

    def to_dict(self):
        data = {'algorithm': self.algorithm, 'level': self.level, 'note': self.note,
                'items': [asdict(i) for i in self.items]}
        if self.frame_coverage is not None:
            data['frame_coverage'] = self.frame_coverage
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(data['algorithm'], [Item(**i) for i in data['items']], data.get('note', ''),
                   data.get('frame_coverage'))


def decide(results):
    """Episode decision: any EXCLUDE -> exclude; else any SALVAGE -> salvage; else anything that should have
    run but did not -> unassessed; else any REVIEW -> review; else keep for full coverage.
    An explicit partial frame scope blocks keep even when no window was applicable."""
    results = list(results)
    levels = {r.level for r in results}
    if EXCLUDE in levels:
        return 'exclude'
    if SALVAGE in levels:
        return 'salvage'
    if FAILED in levels or not results:
        return 'unassessed'
    if REVIEW in levels:
        return 'review'
    # A local PASS or empty visual scope cannot release the unseen frames.
    if any(r.frame_coverage is not None and not frame_coverage_complete(r.frame_coverage) for r in results):
        return 'unassessed'
    return 'keep'


class QualityAlgorithm:
    """Base class for a new quality algorithm (developer side).

    Subclass it, set `spec` (an edc.algorithms.registry.AlgorithmSpec; external ids are team__name) and implement
    `check(episode, params) -> list[Item]`. `episode` gives the robot yaml's data by channel name, e.g.
    `episode.read_signal('joint/arm/left/feedback', 'position')` (SI units), `episode.channels`,
    or `episode.raw(name)` for the source record (raw integer times, sequence numbers).
    Register it under the `edc.algorithms` entry point; `edc batch` then runs it next to the built-in ones.
    """
    spec = None

    def check(self, episode, params):
        """返回 Item 列表；想在报告格子里写一句总结时，返回 AlgorithmResult(spec.id, items, note)。"""
        raise NotImplementedError

    def run(self, context, params):
        result = self.check(context.episode, params)
        items, note = (result.items, result.note) if isinstance(result, AlgorithmResult) else (result, '')
        if not items or not all(isinstance(i, Item) for i in items):
            raise ValueError(f'{self.spec.id}: check() must return a nonempty list of Item')
        return package(items, note)


def package(items, note='', reports=None):
    """检查项存进运行记录的统一格式：一项一份报告，带 edc_item；格子文字放在第一份的 edc_note。
    内置算法把检查项附在自己的原始报告上（reports，与 items 一一对应）；插件没有原始报告。"""
    reports = reports if reports is not None else [{} for _ in items]
    for report, item in zip(reports, items):
        report['edc_item'] = asdict(item)
    reports[0]['edc_note'] = note
    return reports
