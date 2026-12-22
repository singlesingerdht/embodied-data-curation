from hashlib import sha256

from ..src.flash_http import MODEL, BASE_URL

from ..src.store import signature

from ..batch.decisions import require
from ..wire import fits


def plan_row(name, m):
    return dict(
        slot=name,
        sha256=signature(m),
        tasks=[dict(id=t["id"], key=t["key"]) for t in m["tasks"]],
        images=m["images"],
        bytes=m["body_bytes"],
        max_tokens=m["params"]["max_tokens"],
    )


def verify_pack(row, m, body, limits):
    require(
        row == plan_row(row["slot"], m)
        and fits(m, limits)
        and len(body) == row["bytes"]
        and sha256(body).hexdigest() == m["body_sha256"]
        and m["endpoint"] == BASE_URL + "/chat/completions"
        and m["params"]["model"] == MODEL,
        "批次输入、容量或图片变更 " + row["slot"],
    )
