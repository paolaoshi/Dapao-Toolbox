"""Two local media inputs. Join shot lists before previewing; never create a deliverable on queue."""
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import av
import folder_paths
import torch
from comfy import model_management as mm

from . import dapao_timeline_engine as ed


VIDEO_TYPES = "VHS_VIDEOINFO,VHS_FILENAMES,VIDEO,IMAGE,STRING,VIDEO_PATH,FILEPATH,PATH,FILE,VIDEO_FILE,FILENAMES"
VIDEO_EXTENSIONS = ed.VIDEO_EXTENSIONS | {".wmv", ".asf", ".3g2"}
ROOTS = ("input", "output", "temp")


def media_record(path):
    path = Path(path).resolve()
    for kind in ROOTS:
        root = Path(folder_paths.get_directory_by_type(kind)).resolve()
        if path.is_relative_to(root) and path.suffix.lower() in VIDEO_EXTENSIONS and path.is_file():
            return {"type": kind, "subfolder": path.relative_to(root).parent.as_posix()
                    if path.parent != root else "", "filename": path.name}
    raise ValueError("请选择 ComfyUI 的 input、output 或 temp 目录内的视频文件。")


def local_path(raw, kind=None):
    name = str(raw).strip().replace("\\","/")
    if not name or name.startswith("//") or "://" in name or ".." in name.split("/") or "\x00" in name:
        raise ValueError("只支持本机 ComfyUI 目录内的视频，不能使用网络地址。")
    if kind and kind not in ROOTS:
        raise ValueError("未知的视频目录。")
    for tag in ROOTS:
        if name.endswith(f" [{tag}]"):
            kind, name = tag, name[:-len(tag)-3]
            break
    p = Path(name)
    if p.drive and not p.is_absolute():
        raise ValueError("无效的驱动器路径。")
    for source in ((kind,) if kind else ROOTS):
        root = Path(folder_paths.get_directory_by_type(source)).resolve()
        path = (root / p).resolve()
        if path.is_relative_to(root) and path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS:
            return path
    raise ValueError("找不到本机视频，请接 VIDEO、IMAGE、VHS 文件名或有效的本地视频路径。")


def temp_video():
    return Path(folder_paths.get_temp_directory()) / f"dapao_compare_{uuid4().hex}.mp4"


def playable(path):
    record = media_record(path)
    with av.open(str(path), options={"protocol_whitelist":"file","format_whitelist":
            "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,flv,ogg,asf"}) as src:
        if not src.streams.video:
            raise ValueError("没有可播放的视频轨。")
        v = src.streams.video[0]
        a = src.streams.audio
        if (path.suffix.lower() == ".mp4" and v.codec_context.name == "h264"
                and v.pix_fmt in ("yuv420p", "yuvj420p") and (not a or a[0].codec_context.name in ("aac", "mp3"))):
            return record
    # Keep the source intact and use a seekable H.264/AAC proxy for browser-incompatible codecs.
    target = temp_video()
    try:
        ed.process([*ed.MEDIA_INPUT[:-1], ed.MEDIA_INPUT[-1]+",asf", "-threads",3,"-i",path,
                    "-map","0:v:0","-map","0:a:0?", "-vf","pad=ceil(iw/2)*2:ceil(ih/2)*2", "-map_metadata","-1",
                    "-c:v","libx264","-threads",4,"-preset","veryfast","-pix_fmt","yuv420p","-crf",17,
                    "-c:a","aac","-movflags","+faststart",target],timeout=1200,capture=False,
                   check=mm.throw_exception_if_processing_interrupted)
        return media_record(target)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def frame_record(batches, fps):
    target = temp_video()
    try:
        with av.open(str(target),mode="w",options={"movflags":"+faststart"}) as dst:
            stream = dst.add_stream("libx264",rate=Fraction(str(fps)).limit_denominator(1001))
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf":"16","preset":"veryfast","threads":"4"}
            count = 0
            for batch in batches:
                if batch.ndim==3:
                    batch = batch[None]
                if batch.ndim!=4 or batch.shape[-1] not in (1,3,4):
                    raise ValueError("需要 IMAGE 批次，格式为 [帧数, 高度, 宽度, 通道]。")
                for frame in batch:
                    if count%16==0:
                        mm.throw_exception_if_processing_interrupted()
                    rgb = frame[:,:,:3].expand(-1,-1,3)
                    if not count:
                        h,w = rgb.shape[:2]
                        stream.width,stream.height = w+w%2,h+h%2
                    if rgb.shape[:2] != (h,w):
                        raise ValueError("同一对比端口的多个镜头需要统一画幅。")
                    if w%2 or h%2:
                        rgb = torch.nn.functional.pad(rgb,(0,0,0,w%2,0,h%2))
                    arr = (rgb.detach().mul(255).round().clamp_(0,255) if rgb.is_floating_point() else rgb).to("cpu",torch.uint8)
                    f = av.VideoFrame.from_ndarray(arr.contiguous().numpy(),format="rgb24")
                    f.pts = count
                    for packet in stream.encode(f):
                        dst.mux(packet)
                    count += 1
            if not count:
                raise ValueError("收到的画面序列为空。")
            for packet in stream.encode():
                dst.mux(packet)
        return media_record(target)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def resolve_value(value, edge, prompt, depth=0):
    if depth>6:
        raise ValueError("嵌套层数过多，请直接接视频。")
    if isinstance(value, (str,Path)):
        return local_path(value)
    if isinstance(value, dict):
        if value.get("filename"):
            return local_path(str(value.get("subfolder") or "") + ("/" if value.get("subfolder") else "") + value["filename"],value.get("type"))
        for key in ("fullpath","video_path","path","file","video","videos","gifs","filenames","result"):
            if value.get(key) is not None:
                return resolve_value(value[key],edge,prompt,depth+1)
        if "source_fps" in value:
            source = prompt.get(str(edge[0]),{}).get("inputs",{}).get("video") if edge else None
            if isinstance(source,list):
                source = prompt.get(str(source[0]),{}).get("inputs",{}).get("value")
            if isinstance(source,str):
                return local_path(source)
            raise ValueError("视频信息没有源文件，请接视频或帧序列。")
    if isinstance(value, (list,tuple)):
        for item in reversed(value):
            try:
                return resolve_value(item,edge,prompt,depth+1)
            except ValueError:
                continue
        raise ValueError("上游没有返回可用的视频文件，请检查保存格式。")
    if hasattr(value,"save_to"):
        from .dapao_video_timeline import plain_file
        path = plain_file(value)
        if path and path.suffix.lower() in VIDEO_EXTENSIONS:
            return local_path(path)
        target = temp_video()
        value.save_to(str(target))
        return target
    raise ValueError("无法识别的媒体，请接 VIDEO、IMAGE、VHS 文件名或路径。")


def describe(value,edge,prompt,fps=24):
    if value is None:
        return None
    values = value if isinstance(value,list) else [value]
    if not values or all(v is None for v in values):
        return None
    if all(isinstance(x,torch.Tensor) for x in values):
        return frame_record(values,fps)
    return playable(resolve_value(value,edge,prompt))


def first(x):
    return x[0] if isinstance(x,list) and x else x


class DapaoVideoCompare:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "compare"
    RETURN_TYPES = ()
    OUTPUT_NODE = True
    INPUT_IS_LIST = True

    @classmethod
    def INPUT_TYPES(cls):
        inputs = {"forceInput":True, "tooltip":"可接 VIDEO、VHS 文件名、IMAGE 帧序列或本地视频路径。"}
        return {"required": {}, "optional": {
            "original": (VIDEO_TYPES, {**inputs,"display_name":"A · 原视频"}),
            "generated": (VIDEO_TYPES, {**inputs,"display_name":"B · 生成视频"}),
            "enabled": ("BOOLEAN", {"forceInput":True,"display_name":"启用对比 · 可选"}),
            "fps": ("FLOAT", {"default":24.0,"min":1,"max":240,"step":0.01,"display_name":"帧序列 fps","tooltip":"只对 IMAGE 生效。视频保留原帧率。"}),
        }, "hidden": {"prompt":"PROMPT","unique_id":"UNIQUE_ID"}}

    def compare(self,prompt,unique_id,original=None,generated=None,enabled=True,fps=24):
        prompt = first(prompt)
        edges = prompt[str(first(unique_id))]["inputs"]
        active = bool(first(enabled))
        media = [None,None]
        if active:
            for i,(slot,value) in enumerate((("original",original),("generated",generated))):
                try:
                    media[i] = describe(value,edges.get(slot),prompt,first(fps))
                except (ValueError,OSError) as exc:
                    raise ValueError(f"对比 {'AB'[i]} 端 · {exc}") from exc
        return {"ui":{"comparison":media,"compare_active":[active]},"result":()}
