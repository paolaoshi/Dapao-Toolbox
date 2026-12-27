"""ComfyUI integration for the local, non-destructive Dapao linear editor."""
import asyncio
import base64
from contextlib import contextmanager
import json
from pathlib import Path
import re
import tempfile
from uuid import uuid4

import numpy as np
from aiohttp import web
import folder_paths
from server import PromptServer
from comfy_api.latest import InputImpl

from . import dapao_timeline_engine as ed
from .dapao_video_compare import media_record


def resolve(item):
    kind = item.get("type", "input")
    if kind not in ("input", "temp", "output"):
        raise ValueError("未知的媒体来源。")
    return ed.file_at(folder_paths.get_directory_by_type(kind), item.get("file"))


def cache_dir():
    folder = Path(folder_paths.get_temp_directory())/"dapao_timeline"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def describe(plan, file):
    return dict(**media_record(file), duration=plan["duration"], frames=plan["frames"],
                fps=plan["fps"], width=plan["w"], height=plan["h"],
                cuts=[s["start"] for s in plan["clips"][1:]])


def plain_file(video):
    if video is None:
        return None
    # A trimmed/cropped native video may point to its *uncut* file.
    window = getattr(video, "get_active_trim_window", lambda: (0, 0))()
    if any(window) or getattr(video, "_VideoFromFile__crop", None) is not None:
        return None
    try:
        raw = video.get_stream_source()
    except (AttributeError, NotImplementedError):
        return None
    if isinstance(raw, (str, Path)) and Path(raw).is_file():
        return Path(raw).resolve()
    return None


def input_record(video):
    file = plain_file(video)
    if file:
        try:
            return media_record(file)
        except ValueError:
            pass
    preview = cache_dir()/f"input_{uuid4().hex}.mp4"
    video.save_to(str(preview))
    return media_record(preview)


@contextmanager
def incoming(spec, video):
    requires = any(c.get("src") == "@in" for k in ("clips", "sounds") for c in spec.get(k, []))
    if not requires:
        yield resolve
        return
    if video is None:
        raise ValueError("时间线使用了上游视频。请连接原来的 VIDEO，或先在素材箱重新关联。")
    with tempfile.TemporaryDirectory(dir=cache_dir()) as tmp:
        file = plain_file(video)
        if not file:
            file = Path(tmp)/"upstream.mp4"
            video.save_to(str(file))
        def get(item):
            if item["id"] != "@in":
                return resolve(item)
            if item.get("bound"):
                if resolve(item) != file or (item.get("key") and ed.probe(file)["key"] != item["key"]):
                    raise ValueError("上游视频已经更换。请打开时间线，选择「使用新原片」或「重新关联」，再应用。")
            return file
        yield get


class DapaoVideoTimeline:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "edit"
    RETURN_TYPES = ("VIDEO", "FLOAT", "INT", "FLOAT", "INT", "INT", "STRING")
    RETURN_NAMES = ("剪辑视频", "时长（秒）", "总帧数", "帧率", "宽", "高", "切点（秒）")
    DESCRIPTION = ("打开时间线导入视频、分割、拖动、裁剪、变速和混音。应用后输出原生 VIDEO，可接白模选段、保存视频、获取视频组件。"
                   "没有剪辑时直接传递上游原片。项目随工作流保存，源素材留在本机。")
    SEARCH_ALIASES = ["视频剪辑", "剪映", "时间轴", "剪视频", "video timeline", "video editor"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"timeline": ("STRING", {"default": "{}", "dynamicPrompts": False,
                                                       "display_name": "剪辑工程"})},
                "optional": {"video": ("VIDEO", {"display_name": "原视频（选接）"})}}

    @classmethod
    def IS_CHANGED(cls, timeline, video=None):
        spec = ed.parse_plan(timeline)
        if not spec:
            return "pass"
        used = {c["src"] for k in ("clips","sounds") for c in spec.get(k, [])}
        keys = []
        for s in spec.get("sources", []):
            if s["id"] in used and s["id"] != "@in":
                p = resolve(s)
                stat = p.stat()
                keys.append([s["id"], stat.st_size, stat.st_mtime_ns])
        return json.dumps(keys)

    def edit(self, timeline, video=None):
        spec = ed.parse_plan(timeline)
        if not spec:
            if video is None:
                raise ValueError("请打开「时间线剪辑」添加素材并应用，或接入一个 VIDEO 节点。")
            w, h = video.get_dimensions()
            fps, dur = float(video.get_frame_rate()), float(video.get_duration())
            rec = input_record(video)
            result = (video, dur, ed.rnd(dur*fps), fps, int(w), int(h), "")
            return {"ui": {"timeline_result": [{**rec, "original": True, "width":w, "height":h,
                                                "fps":fps,"duration":dur,"frames":result[2],"cuts":[]}]},
                    "result": result}
        import comfy.model_management as mm
        from comfy.utils import ProgressBar
        with incoming(spec, video) as get:
            plan = ed.compile_plan(spec, get)
            bar = ProgressBar(len(plan["clips"])+len(plan["sounds"])+1)
            file = ed.render(plan, cache_dir(), mm.throw_exception_if_processing_interrupted, bar.update_absolute)
        info = describe(plan, file)
        cuts = ", ".join(f"{frame/plan['fps']:.6f}".rstrip("0").rstrip(".") for frame in info["cuts"])
        print(f"[DapaoVideoTimeline] {plan['w']}x{plan['h']} / {plan['fps']:.5g} fps / {plan['frames']} frames / {len(plan['clips'])} clips")
        return {"ui": {"timeline_result": [info]}, "result": (InputImpl.VideoFromFile(str(file)),
                plan["duration"], plan["frames"], plan["fps"], plan["w"], plan["h"], cuts)}


NODE_CLASS_MAPPINGS = {"DapaoVideoTimeline": DapaoVideoTimeline}
NODE_DISPLAY_NAME_MAPPINGS = {"DapaoVideoTimeline": "大炮视频剪辑 · 线性时间线"}


def strip(path, meta):
    # Decode to a single low-resolution contact sheet. No source frames in the project JSON.
    if not meta["video"]:
        return {}
    duration = meta["duration"]
    count = min(64, max(8, ed.rnd(duration/1.5)))
    rows = (count+7)//8
    count = rows*8
    filters = (f"fps={count/duration:.10f}:start_time=0:round=up,scale=144:80:force_original_aspect_ratio=decrease,"
               f"pad=144:80:(ow-iw)/2:(oh-ih)/2:color=0x11151b,setsar=1,tile=8x{rows}:nb_frames={count}")
    data = ed.process([*ed.MEDIA_INPUT, "-threads", "3", "-i", path, "-map", f"0:{meta['vi']}", "-an",
                       "-vf", filters, "-frames:v", 1, "-q:v", 4, "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                      timeout=max(45, duration*.5))
    return {"count":count,"image":base64.b64encode(data).decode("ascii")} if data else {}


def peaks(path, meta):
    if not meta["audio"]:
        return {"peaks":[]}
    rate = max(1000, min(12000, int(8_000_000/meta["duration"])))
    raw = ed.process([*ed.MEDIA_INPUT, "-threads", "2", "-i", path, "-vn", "-map", "0:a:0", "-t", ed.MAX_SECONDS,
                      "-ac", 1, "-ar", rate, "-f", "s16le", "-"], timeout=max(45, meta["duration"]*.35))
    samples = np.frombuffer(raw,dtype="<i2")
    if not len(samples):
        return {"peaks":[]}
    size = max(1, min(12000, int(meta["duration"]*90)))
    width = max(1,(len(samples)+size-1)//size)
    blocks = np.pad(samples,(0,(-len(samples))%width)).reshape(-1,width)
    high = np.maximum(blocks.max(1).astype(np.int32), -blocks.min(1).astype(np.int32))
    return {"peaks":np.rint(255*np.sqrt(high/32768)).astype(int).tolist()}


def scenes(path, meta, body):
    if not meta["video"]:
        raise ValueError("仅能对视频进行切镜检测。")
    start = ed.number(body, "start", 0, 0, meta["duration"])
    end = min(meta["duration"], ed.number(body, "end", meta["duration"], 0, meta["duration"]+.5))
    if end-start <= 0:
        raise ValueError("请先选择需要检测的片段。")
    sensitivity = ed.option(body, "sensitivity", "normal", ("high","normal","low"))
    threshold = {"high":.12,"normal":.22,"low":.36}[sensitivity]
    output = ed.process([*ed.MEDIA_INPUT,"-threads",3,"-ss",start,"-t",end-start,"-i",path,"-map",f"0:{meta['vi']}",
                         "-an","-vf",f"scale=160:-2,select='gt(scene,{threshold})',metadata=print:file=-",
                         "-f","null","-"],timeout=max(90, end-start))
    times = []
    for token in re.findall(rb"pts_time:([\d.]+)", output):
        t = start+float(token)
        if t-(times[-1] if times else start) >= .32 and end-t >= .32:
            times.append(t)
    return {"times":times[:ed.MAX_CLIPS]}


def proxy(path, meta):
    name = cache_dir()/("proxy_"+uuid4().hex+(".mp4" if meta["video"] else ".m4a"))
    args = [*ed.MEDIA_INPUT, "-threads", 3, "-i", path, "-map_metadata", "-1"]
    if meta["video"]:
        args += ["-map", f"0:{meta['vi']}", "-vf", "scale=w='min(iw,960)':h='min(ih,960)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
                 "-c:v","libx264","-threads",4,"-preset","veryfast","-pix_fmt","yuv420p","-crf",22]
    else:
        args += ["-vn"]
    args += ["-map","0:a:0?","-c:a","aac","-movflags","+faststart",name]
    try:
        ed.process(args, timeout=max(120,meta["duration"]*5),capture=False)
    except Exception:
        name.unlink(missing_ok=True)
        raise
    return {"file":"dapao_timeline/"+name.name, "type":"temp"}


def perform(action, body, abort):
    if action == "export":
        spec = ed.parse_plan(body.get("timeline"))
        if not spec:
            raise ValueError("时间线为空。")
        plan = ed.compile_plan(spec, resolve)
        def check():
            if abort():
                raise ValueError("已取消导出。")
        return describe(plan, ed.render(plan, cache_dir(), check))
    path = resolve(body)
    info = ed.probe(path)
    if action == "meta":
        return info
    if action == "scenes":
        return scenes(path, info, body)
    if action in ("strip", "peaks", "proxy"):
        return {"strip":strip, "peaks":peaks, "proxy":proxy}[action](path, info)
    raise ValueError("未知操作。")


_gate = asyncio.Semaphore(3)
_render_gate = asyncio.Semaphore(1)
_preview_gate = asyncio.Semaphore(1)


@PromptServer.instance.routes.post("/dapao/timeline/{action}")
async def timeline_api(request):
    action = request.match_info["action"]
    try:
        if request.content_type != "application/json" or (request.content_length or 0)>2_500_000:
            raise ValueError("请提供剪辑工程数据。")
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求格式错误。")
        if action == "white-preview":
            # A still from the same 24 fps time ruler. Do not enqueue or interrupt a workflow.
            from .dapao_white_studio import preview_palette
            if _preview_gate.locked() or PromptServer.instance.prompt_queue.get_tasks_remaining():
                return web.json_response({"busy":True})
            async with _preview_gate:
                try:
                    return web.json_response(await asyncio.to_thread(preview_palette,body))
                except (OSError,KeyError,TypeError,AttributeError,IndexError):
                    return web.json_response({"error":"预览画面无效，请换一帧重新应用。"},status=400)
                except RuntimeError:
                    return web.json_response({"error":"单帧分色暂时不可用，等队列空闲后重试。"},status=503)
        async with (_render_gate if action == "export" else _gate):
            if request.transport is None:
                raise ValueError("已取消。")
            reply = await asyncio.to_thread(perform, action, body, lambda: request.transport is None)
        return web.json_response(reply)
    except (KeyError, ValueError, OSError, RuntimeError, TypeError, OverflowError) as exc:
        return web.json_response({"error":str(exc)[:650]}, status=400)
