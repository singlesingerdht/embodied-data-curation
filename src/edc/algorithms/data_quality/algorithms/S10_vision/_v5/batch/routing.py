"""Source-aware routing; the model's original row and certified coverage stay intact."""

from pathlib import Path
from .decisions import require


def sources(ep, plan, key):
    result = []
    for atom in plan["edges"][key]["atoms"]:
        row = ep.annotations[plan["atoms"][atom]["parent"]]
        seg = ep.segments[row.segment]
        require(row.camera == seg.camera and seg.id == row.segment, "incorrect source mapping")
        result.append(
            dict(
                atom=atom,
                annotation_id=row.id,
                camera=row.camera,
                video_id=seg.id,
                path=str(Path(seg.path).resolve()),
                sha256=seg.sha256,
                local=row.local,
                original=row.caption,
                clause=plan["atoms"][atom]["clause"],
            )
        )
    return result


def shared(a, b):
    # Aliased inputs or copies of a video cannot provide independent camera evidence.
    return any(a[k] and a[k] == b[k] for k in ("video_id", "path", "sha256", "camera"))
