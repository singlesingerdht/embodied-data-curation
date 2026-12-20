from bisect import bisect_left,bisect_right
from io import BytesIO
from collections import defaultdict
from fractions import Fraction
from math import ceil
from time import perf_counter

from .common import save, sha, took, require
from .common import CAMERAS
CFG={"jpeg_quality":87}
from .physical import measure

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def decode(cam, bounds, videos, *, with_end=False):
    lo,hi=bounds
    with av.open(str(videos[cam])) as src:
        st=src.streams.video[0]
        st.thread_type="AUTO"
        st.thread_count=4
        zero=st.start_time
        require(zero is not None, "missing PTS origin")
        src.seek(zero+int(lo/st.time_base),stream=st,backward=True)
        frames, seconds=[], []
        for f in src.decode(st):
            require(f.pts is not None and f.time_base==st.time_base, "invalid PTS")
            sec=float((f.pts-zero)*st.time_base)
            if sec>hi:
                break
            if sec>=lo:
                require(not seconds or sec>seconds[-1], "unordered PTS")
                frames.append(f)
                seconds.append(sec)
        end=min(hi,float(st.duration*st.time_base)) if st.duration else hi
        require(seconds and seconds[0]-lo < max(.15,1.5/float(st.average_rate)) and end-seconds[-1] < max(.15,1.5/float(st.average_rate)) and end>lo, "video coverage")
        meta=dict(start_pts=zero,time_base=str(st.time_base),first_s=seconds[0],last_s=seconds[-1],
                  frames=len(frames),fps=str(st.average_rate))
    return (frames,seconds,meta,end) if with_end else (frames,seconds,meta)


def slices(cam,contexts,videos):
    """Seek once for a bounded group. Apply V1 inclusive time bounds to each slice."""
    bounds=(min(x[0] for x in contexts),max(x[1] for x in contexts))
    frames,ts,meta,end=decode(cam,bounds,videos,with_end=True)
    tolerance=max(.15,1.5/float(Fraction(meta["fps"])))
    for lo,hi in contexts:
        start=bisect_left(ts,lo)
        stop=bisect_right(ts,hi)
        seconds=ts[start:stop]
        require(seconds and seconds[0]-lo<tolerance and min(hi,end)-seconds[-1]<tolerance
                and min(hi,end)>lo,"video coverage")
        yield frames[start:stop],seconds,dict(meta,first_s=seconds[0],last_s=seconds[-1],frames=len(seconds))


def clip(dest, frames, meta):
    # Rebase local playback to zero, retaining original PTS differences.
    with av.open(str(dest), "w", options={"movflags":"+faststart"}) as container:
        st=container.add_stream("libx264", rate=Fraction(meta["fps"]))
        st.width,st.height=frames[0].width,frames[0].height
        st.pix_fmt="yuv420p"
        st.options={"preset":"veryfast","crf":"19","threads":"4"}
        st.codec_context.time_base=Fraction(meta["time_base"])
        origin=frames[0].pts
        for f in frames:
            prior=f.pts
            try:
                f.pts-=origin
                container.mux(st.encode(f))
            finally:
                f.pts=prior
        container.mux(st.encode())


def save_images(folder, wid, selected, encoded=None):
    if encoded is None:
        encoded={}
    selected.sort(key=lambda x:(x[0]["time_s"], x[0]["camera"]))
    out=[]
    for i,(row,im) in enumerate(selected,1):
        fid=f"F{i:02d}"
        path=folder/(fid+".jpg")
        key=(row["camera"],row["pts"])
        if key not in encoded:
            buf=BytesIO()
            im.save(buf,format="JPEG",quality=CFG["jpeg_quality"],subsampling=2)
            encoded[key]=buf.getvalue()
        data=encoded[key]
        path.write_bytes(data)
        row.update(id=fid,uid=wid+"/"+fid,file=path.name,sha256=sha(data),bytes=len(data))
        out.append(row)
    return out


def contact(folder, rows):
    canvas=Image.new("RGB",(4*320,ceil(len(rows)/4)*225),"#101827")
    draw=ImageDraw.Draw(canvas)
    for i,r in enumerate(rows):
        with Image.open(folder/r["file"]) as img:
            img.thumbnail((316,192))
            x=i%4*320
            y=i//4*225
            canvas.paste(img,(x+(320-img.width)//2,y+2))
        label=f'{r["id"]}   {r["time_s"]:06.3f}s   {r["camera"]}'
        draw.text((x+8,y+196),label,fill="white",font=ImageFont.load_default(size=16))
    canvas.save(folder/"contact.jpg",quality=90)
