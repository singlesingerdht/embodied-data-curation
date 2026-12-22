"""Generate an anonymous three-view episode. No request or credential is needed."""

from fractions import Fraction
import hashlib
import json
from pathlib import Path


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create(folder):
    import av
    import numpy as np

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=False)
    root = folder / "take"
    root.mkdir()
    save(
        folder / "dataset.yaml",
        dict(
            schema_version=1,
            id="synthetic",
            version="1",
            episodes=[dict(id="example", format="episode", path="take", selector={})],
        ),
    )
    save(root / "trajectory.json", dict(data=[dict(timestamp=i / 10, position=[i / 10]) for i in range(40)]))
    spec = dict(id="example", selector={}, unit="s", primary_camera="overhead", cameras=[], segments=[])
    for i, (camera, role) in enumerate(
        [("overhead", "head"), ("close", "left_wrist"), ("side", "right_wrist")]
    ):
        spec["cameras"].append(dict(id=camera, role=role))
        video = root / (camera + ".mp4")
        rate = 14 + i
        with av.open(str(video), "w") as con:
            stream = con.add_stream("mpeg4", rate=rate)
            stream.codec_context.width = 112
            stream.codec_context.height = 80
            stream.codec_context.pix_fmt = "yuv420p"
            for n in range(rate * 4):
                rgb = np.full((80, 112, 3), 40 + 42 * i, dtype=np.uint8)
                rgb[20:40, 20 + n : 40 + n] = 210
                frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
                frame.pts = n + rate
                frame.time_base = Fraction(1, rate)
                for packet in stream.encode(frame):
                    con.mux(packet)
            for packet in stream.encode():
                con.mux(packet)
        digest = hashlib.sha256(video.read_bytes()).hexdigest()
        sid = camera + "-part"
        clock = root / (sid + ".clock.json")
        start = 12 + i * 0.05
        clock_hash = save(
            clock,
            dict(
                episode_id=spec["id"],
                segment_id=sid,
                primary_camera=spec["primary_camera"],
                video_sha256=digest,
                status="verified",
                curves=[dict(local=[0, 4], top=[start, start + 4])],
            ),
        )
        labels = root / (sid + ".flora.json")
        claim = "Etch the prism with a " + (
            "stylus in the left hand." if i == 0 else "burin in the right hand."
        )
        checksum = save(labels, dict(segments=[dict(uid=camera, caption=claim, start_s=0.2, end_s=2.3)]))
        spec["segments"].append(
            dict(
                id=sid,
                camera=camera,
                channel=camera,
                video=video.name,
                video_sha256=digest,
                annotations=[dict(path=labels.name, sha256=checksum, fields={"id": "uid"})],
                time_mapping=dict(path=clock.name, sha256=clock_hash),
            )
        )
    save(root / "s10.json", dict(episodes=[spec]))
    return root


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    create(parser.parse_args().new_directory)
