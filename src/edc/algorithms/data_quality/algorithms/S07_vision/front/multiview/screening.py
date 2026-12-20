"""Conservative screening of existing review windows, with optional task verification."""

from copy import deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
import re

from ..flora_adapter import is_number
CANDIDATES_FILE = "multiview.candidates.json"


SCREENING_SCHEMA = "s07_multiview_screening_v1.0"
SCREENING_POLICY = "conservative_task_outcome_v1"
EXCLUSION_REASONS = {"benign_motion", "normal_pause", "suboptimal_but_successful"}
PASS_REASONS = {"suspected_anomaly", "insufficient_evidence"}
CANDIDATE_FIELDS = ("episode_candidate_id", "start_s", "end_s", "duration_s", "support_cameras")
OUTCOME_CUE = re.compile(
    r"\b(?:"
    r"(?:fail(?:s|ed)?\s+to|(?:was|were)\s+(?:not\s+able|unable)\s+to|(?:did|does)\s+not)\s+"
    r"(?:grasp|secure|hold|pick\s+up|place|pour|insert|release|reach|complete)\b"
    r"|(?:has|have|had)\s+to\s+(?:retry|try\s+again)\b"
    r"|(?:make|makes|made)\s+no\s+progress\b"
    r"|return(?:s|ed)?\s+to\s+(?:its|the)\s+(?:previous|prior)\s+state\b"
    r"|(?:causing|caused)\s+.{1,48}?\s+to\s+(?:drop|fall)\b"
    r")", re.IGNORECASE)


@dataclass(frozen=True)
class TaskOutcomeEvidence:
    """A verifier's observation localized independently to the reference video clock."""

    episode_id: str
    episode_candidate_id: str
    reference_camera: str
    start_s: float
    end_s: float
    reason: str
    source: str
    evidence_ref: str
    observation: str
    reference_timing_verified: bool = False
    verified_task_outcome: bool = False
    target_events_ruled_out: bool = False


def source_candidates(reviews):
    # Canonical JSON identifies the whole fusion document for both fresh and reloaded runs.
    payload = json.dumps(reviews, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {"file": f"{reviews['episode_id']}.{CANDIDATES_FILE}",
            "canonical_json_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest()}


def screening_summary(rows):
    passed = [row["episode_candidate_id"] for row in rows if row["screening_decision"] == "pass"]
    excluded = [row["episode_candidate_id"] for row in rows if row["screening_decision"] == "exclude"]
    return (dict(original_candidate_count=len(rows), pass_count=len(passed), exclude_count=len(excluded)),
            passed, excluded)


def _verified_outcome(evidence, reviews, candidate):
    return (isinstance(evidence, TaskOutcomeEvidence)
            and evidence.episode_id == reviews["episode_id"]
            and evidence.episode_candidate_id == candidate["episode_candidate_id"]
            and evidence.reference_camera == reviews["reference_camera"]
            and isinstance(evidence.reason, str) and evidence.reason in (EXCLUSION_REASONS | {"suspected_anomaly"})
            and all(isinstance(value, str) and value.strip()
                    for value in (evidence.source, evidence.evidence_ref, evidence.observation))
            and all(map(is_number, (evidence.start_s, evidence.end_s)))
            and 0 <= evidence.start_s < evidence.end_s <= reviews["reference_duration_s"]
            and evidence.reference_timing_verified is True and evidence.verified_task_outcome is True
            and type(evidence.target_events_ruled_out) is bool)


def _dense_evidence(candidate, pointer):
    evidence = candidate.get("supporting_evidence")
    if not isinstance(evidence, list) or any(not isinstance(item, dict) for item in evidence):
        raise ValueError(f"Invalid supporting evidence at {pointer}")
    references = []
    for index, item in enumerate(evidence):
        if not {"dense_segment_id", "camera_id", "source_ref", "score"} <= item.keys():
            raise ValueError(f"Incomplete supporting evidence at {pointer}/supporting_evidence/{index}")
        rationale = item.get("rationale")
        cue = OUTCOME_CUE.search(rationale) if item.get("evidence_eligible") is True and isinstance(rationale, str) else None
        references.append({"fusion_pointer": f"{pointer}/supporting_evidence/{index}",
                           "dense_segment_id": item["dense_segment_id"], "camera_id": item["camera_id"],
                           "source_ref": deepcopy(item["source_ref"]), "score": item["score"],
                           "outcome_cue": cue.group() if cue else None})
    return references


def screen_reviews(reviews, *, verifier=None):
    """Build a sidecar without mutating fusion results. Verifier takes (reviews, candidate).

    It returns TaskOutcomeEvidence or None. Observations must use the reference clock
    independently of any assumed inter-camera timing. The CLI supplies no verifier.
    """
    decisions = []
    for index, candidate in enumerate(reviews["episode_candidates"]):
        pointer = f"/episode_candidates/{index}"
        dense_refs = _dense_evidence(candidate, pointer)
        observed = verifier(reviews, candidate) if verifier is not None else None
        verified = _verified_outcome(observed, reviews, candidate)
        start, end = candidate["start_s"], candidate["end_s"]
        possible_anomaly = any(row["outcome_cue"] for row in dense_refs) or (
            verified and observed.reason == "suspected_anomaly" and start < observed.end_s and observed.start_s < end)
        exclusion_supported = (verified and observed.reason in EXCLUSION_REASONS
                               and observed.target_events_ruled_out is True and observed.start_s <= start
                               and end <= observed.end_s)
        decision, reason = "pass", "insufficient_evidence"
        if possible_anomaly:
            reason = "suspected_anomaly"
        elif exclusion_supported:
            decision, reason = "exclude", observed.reason
        evidence = {"supporting_dense_refs": dense_refs,
                    "associated_actions_pointer": f"{pointer}/associated_actions",
                    "context_actions_pointer": f"{pointer}/context_actions",
                    "evidence_conflicts_pointer": f"{pointer}/evidence_conflicts",
                    "task_verification": asdict(observed) if verified else None}
        row = {key: deepcopy(candidate[key]) for key in CANDIDATE_FIELDS}
        decisions.append(dict(row, fusion_pointer=pointer, screening_decision=decision, screening_reason=reason,
                              evidence=evidence))
    summary, passed, excluded = screening_summary(decisions)
    return {"schema_version": SCREENING_SCHEMA, "policy": SCREENING_POLICY, "episode_id": reviews["episode_id"],
            "reference_camera": reviews["reference_camera"], "alignment_status": reviews["alignment_status"],
            "candidate_time_basis": reviews["candidate_time_basis"], "source_candidates": source_candidates(reviews),
            "verification_provider_configured": verifier is not None, "summary": summary, "candidates": decisions,
            "pass_candidate_ids": passed, "excluded_candidate_ids": excluded}
