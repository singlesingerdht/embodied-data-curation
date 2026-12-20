"""Find sparse wrist observations before opening. No inference of object state."""
from .focus import WRISTS

# Same spacing as the turn sampler. This is a coverage limit, not a slip threshold.
TURN_SPACING = 2.1
GUIDE = ("按腕帧比较张开前的接触点、对象相对指尖的位置和随动，再看张开及再次闭合。"
         "区分视角变化、遮挡、支撑、正常换握或交接。主动张开不能说明此前是否受控。"
         "在对应attempt的fact与frames中引用张开前后实际可见的依据。"
         "若先失控再主动张开，分开记录控制结束与后续开爪，非预期物体变化列入events。"
         "若同目标独立重启，另列attempt并引用其前后腕帧。持续受控调整不要标重新执行。"
         "不得按反向变化推定失控或重试。")


def _measured(g, direction):
    f = g.get("grip") or {}
    return (f.get("feedback") == "changed" and f.get("actual") == direction
            and any(m.get("kind") == "gripper" for m in g.get("members", ())))


def wrist_chains(plan, rows, arm):
    """Use actual frame times. Require an uninterrupted same-arm opening/closing pair."""
    cam = WRISTS[arm]
    groups = [g for g in plan["groups"] if g.get("arm") == arm]
    contacts = sorted((g for g in groups if g.get("kind") == "contact"), key=lambda g:g["peak"])
    wrist = sorted((r for r in rows if r["camera"] == cam), key=lambda r:r["time_s"])
    frames = {reason:r for r in wrist for reason in r.get("reasons", ())}
    for i,(a,b) in enumerate(zip(contacts,contacts[1:])):
        if not _measured(a,"opening") or not _measured(b,"closing"):
            continue
        if a["span"][1] > b["span"][0] or b["peak"] - a["peak"] > 5:
            continue
        opening,closing = a["id"],b["id"]
        first = frames.get(opening+"-before")
        last = frames.get(closing+"-after")
        if not first or not last or first["time_s"] >= a["span"][0] or last["time_s"] <= b["span"][1]:
            continue
        # Reconstruct the original gap even after an auxiliary slot has moved.
        before = [r for r in wrist if r["time_s"] < first["time_s"]
                  and opening+"-preopen" not in r.get("reasons", ())]
        if not before:
            continue
        lo,hi = before[-1]["time_s"],first["time_s"]
        if hi-lo <= TURN_SPACING or (i and contacts[i-1]["span"][1] > lo):
            continue
        if any(x < last["time_s"] and y > lo for x,y in plan["gaps"]):
            continue
        turns = [t for g in groups for t,kind in g.get("motion", ())
                 if kind in ("折返","转向") and lo < t < hi]
        if turns:
            seq = [r for r in wrist if lo <= r["time_s"] <= last["time_s"]]
            yield opening,closing,lo,hi,turns,seq


def navigation(plan, rows):
    """Emit only real final ids in chronological order, including both sides of contact."""
    return [(arm,k,j,seq) for arm in WRISTS for k,j,_,_,_,seq in wrist_chains(plan,rows,arm)]
