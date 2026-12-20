"""Original Stage1 and three-view H fusion, isolated from old detector packages."""
from pathlib import Path
import shutil
from .common import CAMERAS,read,save,require
from .dataset import safe
from .front.pipeline import process_episode
from .front.multiview import inputs
from .front.multiview.pipeline import build_results
from .front.multiview.screening import screen_reviews
from .front.multiview.head_priority import implementation_digest,digest
from .front.multiview.trigger_policy import result_configuration

STAGE=read(Path(__file__).parent/"config/default.json")
H=inputs.load_config(alignment_mode="assume-zero",trigger_policy=inputs.HEAD_POLICY)
VALID=("completed","completed_with_warnings")


def stage_ok(doc,u,cam):
    return (doc["schema_version"]=="s07_stage1_v1.1" and doc["episode_id"]==u["name"]
            and doc["camera_id"]==cam and doc["configuration"]==STAGE and doc["processing_status"] in VALID
            and {x["file_id"]:x["sha256"] for x in doc["source_files"]}==
                {kind:u["hash"][cam+"."+kind] for kind in ("annotation","dense")}
            and doc["annotation_raw"]==read(u["annotation"][cam])
            and [r["raw"] for r in doc["dense_records"]]==dense(u,cam))


def dense(u,cam):
    import json
    return [json.loads(line) for line in u["dense"][cam].read_bytes().splitlines() if line.strip()]


def candidate_ok(h,unit,sources):
    p=h["strategy_provenance"]
    return (h["schema_version"]=="s07_multiview_v1.0" and h["episode_id"]==unit and
            h["processing_status"] in VALID and h["configuration"]==result_configuration(H) and
            p["configuration_sha256"]==digest(h["configuration"]) and
            p["implementation_sha256"]==implementation_digest() and
            p["stage1_sha256"]=={c:sources[c]["sha256"] for c in CAMERAS})


def load_front(u,folder):
    ep,unit=u["episode"],u["name"]
    folder.mkdir(parents=True,exist_ok=True)
    audit={}
    for cam in CAMERAS:
        for attr,suffix in (("annotation","annotation.json"),("dense","dense.jsonl")):
            shutil.copyfile(u[attr][cam],folder/(cam+"."+suffix))
        doc=process_episode(folder,cam,STAGE)
        require(stage_ok(doc,u,cam),f"{cam} Stage1 不完整 {doc.get('processing_status')}")
        save(folder/(cam+".s07_stage1.json"),doc)
        audit[cam]="generated"
    _,sources=inputs.load_episode(folder,CAMERAS)
    prefix=unit+".multiview."
    timeline,h,sync=build_results(unit,sources,H)
    require(candidate_ok(h,unit,sources),"H 无法获得有效候选输入 "+h["processing_status"])
    save(folder/(prefix+"sync_report.json"),sync)
    save(folder/(prefix+"timeline.json"),timeline)
    save(folder/(prefix+"candidates.json"),h)
    screen=screen_reviews(h)
    audit.update(H="generated",screening="generated")
    save(folder/(prefix+"screening.json"),screen)
    passed=screen["pass_candidate_ids"]
    windows={safe(c["episode_candidate_id"]):c for c in h["episode_candidates"] if c["episode_candidate_id"] in passed}
    require(list(windows)==passed,"Screening 与 H 索引不符")
    views={cam:dict(annotation=read(u["annotation"][cam]),dense_records=dense(u,cam)) for cam in CAMERAS}
    front=dict(reference_duration_s=h["reference_duration_s"],alignment=h["alignment_status"],views=views)
    save(folder/"source.json",dict(hash=u["hash"],policy=h["strategy_provenance"],reuse=audit,
                                 episode=ep,unit=unit,offset=u["offset"],passed=passed))
    return front,windows,audit
