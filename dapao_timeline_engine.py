"""Frame-based EDL compilation and streaming FFmpeg renderer for Dapao Video Timeline.
Times in the project are source seconds. Program positions are always integer output
frames. Original videos are opened read-only. No shell, URL or user filter strings.
"""
from __future__ import annotations

import contextlib
import functools
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from fractions import Fraction
from uuid import uuid4

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".ts", ".mts", ".m2ts", ".flv", ".mpg", ".mpeg", ".ogv", ".3gp"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".aac", ".flac", ".m4a", ".ogg", ".opus", ".aif", ".aiff"}
EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS
# Keep network protocols, manifests, concat scripts and image sequences out of media inputs.
MEDIA_INPUT = ["-protocol_whitelist", "file", "-format_whitelist",
               "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,flv,ogg,mp3,wav,aac,flac,aiff"]
RATE = 48000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RATIOS = {"16:9": 16/9, "9:16": 9/16, "1:1": 1, "4:3": 4/3, "3:4": 3/4, "21:9": 21/9, "4:5": .8}
EDGES = (0, 480, 720, 864, 1080, 1280, 1920, 2560, 3840)
RATES = (0, 23.976, 24, 25, 29.97, 30, 50, 59.94, 60)
MAX_CLIPS = 256
MAX_SECONDS = 14400
MAX_SOURCES = 96


def file_at(root, name):
    if not isinstance(name, str) or not name or len(name) > 1024 or any(c in name for c in "\0:\n\r"):
        raise ValueError("素材文件名无效。请在剪辑器中重新选择文件。")
    parts = name.replace("\\", "/").split("/")
    if any(x in ("", ".", "..") or x.endswith((" ", ".")) for x in parts):
        raise ValueError("仅支持当前素材目录内的相对路径。")
    root = Path(root).resolve()
    p = root.joinpath(*parts).resolve()
    if not p.is_relative_to(root) or p.suffix.lower() not in EXTENSIONS:
        raise ValueError("请使用本地视频或音频文件。")
    if not p.is_file():
        raise ValueError(f"素材丢失：{p.name}。请在素材箱重新关联。")
    return p


def binary(name="ffmpeg"):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"找不到 {name}，请检查 ComfyUI 启动环境的 PATH。")
    return path


def process(args, timeout=120, check=None, probe=False, capture=True):
    exe = binary("ffprobe" if probe else "ffmpeg")
    cmd = [exe, "-hide_banner", "-loglevel", "error"]
    if not probe:
        cmd += ["-nostdin", "-filter_threads", "2", "-filter_complex_threads", "2"]
    cmd += list(map(str, args))
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.PIPE, creationflags=NO_WINDOW) as proc:
        started = time.monotonic()
        try:
            while True:
                try:
                    out, err = proc.communicate(timeout=.35 if check else timeout)
                    break
                except subprocess.TimeoutExpired:
                    if check:
                        check()
                    if time.monotonic() - started >= timeout:
                        raise ValueError("处理超时，请缩短片段或降低输出分辨率。")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    if proc.returncode:
        reason = err.decode("utf-8", "replace").strip()[-560:]
        raise ValueError("无法处理媒体，请核对文件和格式。" + reason)
    return out


def positive(num):
    try:
        n = float(num)
        return n if n > 0 and math.isfinite(n) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def fps_fraction(value):
    try:
        rate = Fraction(str(value)).limit_denominator(100000)
        if 1 <= rate <= 240:
            for f in (24000, 30000, 60000, 120000):
                if abs(float(rate) - f/1001) < .001:
                    return Fraction(f, 1001)
            return rate
    except (ValueError, ZeroDivisionError):
        pass
    return Fraction(24)


def probe(path):
    stat = path.stat()
    return _probe(path, stat.st_mtime_ns, stat.st_size).copy()


@functools.lru_cache(maxsize=192)
def _probe(path, stamp, size):
    data = json.loads(process([*MEDIA_INPUT, "-show_entries",
        "format=duration:stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration,sample_aspect_ratio:stream_tags=rotate:stream_side_data=rotation:stream_disposition=attached_pic",
        "-of", "json", path], timeout=35, probe=True))
    streams = data.get("streams", [])
    video = next((v for v in streams if v["codec_type"] == "video" and not v.get("disposition", {}).get("attached_pic")), {})
    audio = next((v for v in streams if v["codec_type"] == "audio"), {})
    if not video and not audio:
        raise ValueError(f"{path.name} 不含视频或音频流。")
    duration = positive((video or audio).get("duration")) or positive(data.get("format", {}).get("duration"))
    if not duration:
        raise ValueError(f"{path.name} 缺少可用的时长。")
    width, height = video.get("width", 0), video.get("height", 0)
    rotation = next((x["rotation"] for x in video.get("side_data_list", []) if "rotation" in x),
                    video.get("tags", {}).get("rotate", 0))
    sar = video.get("sample_aspect_ratio", "1:1").split(":")
    if len(sar) == 2 and positive(sar[0]) and positive(sar[1]):
        width = round(width * float(sar[0])/float(sar[1]))
    if abs(float(rotation)) % 180 == 90:
        width, height = height, width
    fr = fps_fraction(video.get("avg_frame_rate") if video.get("avg_frame_rate") != "0/0" else video.get("r_frame_rate"))
    return dict(duration=duration, width=width, height=height, fps=float(fr), rational=str(fr),
                audio=bool(audio), video=bool(video), codec=video.get("codec_name", ""), acodec=audio.get("codec_name", ""),
                vi=video.get("index", -1), key=f"{size:x}-{stamp:x}")


def rnd(x):
    return math.floor(x + .5)


def even(x):
    return max(2, 2*rnd(x/2))


def number(obj, field, default, lo, hi):
    v = obj.get(field, default)
    if type(v) not in (int, float) or not lo <= v <= hi or not math.isfinite(v):
        raise ValueError(f"{field} 超出范围，请填写 {lo:g}–{hi:g}。")
    return v


def option(obj, field, default, choices):
    v = obj.get(field, default)
    if type(v) not in (int, float, str) or v not in choices:
        raise ValueError(f"无法识别 {field} 选项。")
    return v


def parse_plan(raw):
    if raw is None or raw == "" or raw == "{}":
        return None
    if not isinstance(raw, str) or len(raw) > 1500000:
        raise ValueError("请使用时间线编辑器保存工程。")
    try:
        spec = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("剪辑数据无法读取。请重新打开编辑器。") from exc
    if not isinstance(spec, dict) or spec.get("v") != 1:
        raise ValueError("不支持的剪辑工程版本。")
    for field, limit in (("sources", MAX_SOURCES), ("clips", MAX_CLIPS), ("sounds", MAX_CLIPS)):
        arr = spec.get(field, [])
        if not isinstance(arr, list) or len(arr) > limit or any(not isinstance(x, dict) for x in arr):
            raise ValueError(f"请确认 {field} 列表格式，最多支持 {limit} 项。")
    if not spec.get("clips"):
        raise ValueError("请先向主轨加入视频片段。")
    if not isinstance(spec.get("master", {}), dict):
        raise ValueError("画布设置无效。")
    return spec


def compile_plan(spec, resolve):
    """Resolve only items on the timeline. Never require unused library assets."""
    catalog, assets = {}, {}
    for s in spec.get("sources", []):
        sid = s.get("id")
        if not isinstance(sid, str) or not sid or len(sid) > 96 or sid in catalog:
            raise ValueError("素材编号缺失或重复。")
        catalog[sid] = s
    def asset(c):
        sid = c.get("src")
        if not isinstance(sid, str) or sid not in catalog:
            raise ValueError("时间线上有素材未关联，请重新关联后再运行。")
        if sid not in assets:
            s = catalog[sid]
            path = resolve(s)
            info = probe(path)
            if s.get("key") and s["key"] != info["key"] and sid != "@in":
                raise ValueError(f"{path.name} 已被替换，请在素材箱重新关联后再应用。")
            assets[sid] = {**info, "path": path}
        return assets[sid]

    m = spec.get("master", {})
    first = asset(spec["clips"][0])
    if not first["video"]:
        raise ValueError("主轨仅支持视频。")
    w, h = first["width"], first["height"]
    if spec["clips"][0].get("rotation", 0) in (90, 270):
        w, h = h, w
    ratio = option(m, "ratio", "source", ["source", *RATIOS])
    aspect = RATIOS.get(ratio, w/h)
    edge = option(m, "edge", 0, EDGES) or max(w, h)
    w, h = (even(edge), even(edge/aspect)) if aspect >= 1 else (even(edge*aspect), even(edge))
    if w*h > 34000000 or max(w,h) > 8192:
        raise ValueError("画布过大，请在画布设置中选择更小的长边。")
    rate = option(m, "fps", 0, RATES)
    fr = fps_fraction(rate or first["rational"])
    fps = float(fr)
    crf = {"high": 15, "normal": 18, "fast": 22}[option(m, "quality", "normal", ("high", "normal", "fast"))]
    fit = option(m, "fit", "contain", ("contain", "cover"))

    def segment(c, kind, start):
        source = asset(c)
        picture = kind == "clips"
        if not source["video" if picture else "audio"]:
            raise ValueError("请检查轨道上的素材类型。")
        d = source["duration"]
        a = number(c, "in", 0, 0, d)
        b = min(d, number(c, "out", d, 0, d + max(.001, .51/source["fps"])))
        speed = number(c, "speed", 1, .25, 4)
        if b <= a:
            raise ValueError("出点必须晚于入点。")
        count = max(1, rnd((b-a) * fps/speed))
        duration = count/fps
        at = start if picture else rnd(number(c, "at", 0, 0, MAX_SECONDS)*fps)
        if at < start:
            raise ValueError("独立音轨出现重叠，请移动片段后再试。")
        if duration > MAX_SECONDS:
            raise ValueError("请缩短素材。")
        vol = number(c, "volume", 1, 0, 2)
        if c.get("mute") or m.get("muteVideo" if picture else "muteAudio"):
            vol = 0
        return dict(src=source, a=a, b=b, n=count, speed=speed, start=at, sec=duration,
                    vol=vol, fadeIn=min(duration, number(c, "fadeIn", 0, 0, MAX_SECONDS)),
                    fadeOut=min(duration, number(c, "fadeOut", 0, 0, MAX_SECONDS)),
                    fadePicture=c.get("fadePicture", True) is True,
                    rotation=option(c, "rotation", 0, (0, 90, 180, 270)), flip=c.get("flip") is True,
                    fit=option(c, "fit", "default", ("default", "contain", "cover")),
                    zoom=number(c, "zoom", 1, 1, 4), x=number(c, "x", 0, -1, 1), y=number(c, "y", 0, -1, 1))
    result = dict(w=w, h=h, fps=fps, rate=fr, crf=crf, fit=fit)
    for kind in ("clips", "sounds"):
        segments, pos = [], 0
        for c in spec.get(kind, []):
            item = segment(c, kind, pos)
            pos = item["start"] + item["n"]
            segments.append(item)
        if kind == "clips":
            if pos > MAX_SECONDS*fps:
                raise ValueError("请将单个工程控制在四小时内。")
            result["frames"] = pos
        result[kind] = segments
    result["duration"] = result["frames"]/fps
    return result

def geometry(s, plan):
    iw, ih = s["src"]["width"], s["src"]["height"]
    if s["rotation"] in (90, 270):
        iw, ih = ih, iw
    w, h = plan["w"], plan["h"]
    fit = plan["fit"] if s["fit"] == "default" else s["fit"]
    factor = (max if fit == "cover" else min)(w/iw, h/ih) * s["zoom"]
    rw, rh = even(iw*factor), even(ih*factor)
    if rw*rh > 160_000_000 or max(rw, rh) > 32760:
        raise ValueError("缩放后的图像过大，请减小缩放或输出长边。")
    x, y = rnd(abs(rw-w)*(s["x"]+1)/4)*2, rnd(abs(rh-h)*(s["y"]+1)/4)*2
    return rw, rh, x, y


def picture_filters(s, plan):
    w, h = plan["w"], plan["h"]
    rw, rh, x, y = geometry(s, plan)
    filters = [f"trim=duration={s['b']-s['a']:.9f}", "settb=AVTB", f"setpts=(PTS-STARTPTS)/{s['speed']:.9f}",
               f"fps={plan['rate']}:round=near:start_time=0:eof_action=pass"]
    filters.extend({0: [], 90: ["transpose=clock"], 180: ["hflip", "vflip"], 270: ["transpose=cclock"]}[s["rotation"]])
    if s["flip"]:
        filters.append("hflip")
    filters.extend([f"scale={rw}:{rh}:flags=lanczos", "setsar=1", "format=yuv420p"])
    if rw>w or rh>h:
        filters.append(f"crop={min(rw,w)}:{min(rh,h)}:{x if rw>w else 0}:{y if rh>h else 0}")
    if rw<w or rh<h:
        filters.append(f"pad={w}:{h}:{x if rw<w else 0}:{y if rh<h else 0}:black")
    filters.extend([f"tpad=stop_mode=clone:stop={s['n']}", f"trim=end_frame={s['n']}",
                    f"setpts=N/({plan['rate']}*TB)"])
    if s["fadePicture"]:
        if s["fadeIn"]:
            filters.append(f"fade=t=in:st=0:d={s['fadeIn']:.8f}")
        if s["fadeOut"]:
            filters.append(f"fade=t=out:st={s['sec']-s['fadeOut']:.8f}:d={s['fadeOut']:.8f}")
    return ",".join(filters)


def sample_count(plan, frame):
    return rnd(frame*RATE/plan["fps"])


def sound_filters(s, samples, silence=False):
    filters = [f"atrim=duration={s['b']-s['a']:.9f}", "asetpts=PTS-STARTPTS",
               f"aresample={RATE}:async=1:first_pts=0", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if not silence:
        speed = s["speed"]
        while speed > 2:
            filters.append("atempo=2")
            speed /= 2
        while speed < .5:
            filters.append("atempo=0.5")
            speed *= 2
        if speed != 1:
            filters.append(f"atempo={speed:.9f}")
        filters.append(f"volume={s['vol']:.6f}")
        if s["fadeIn"]:
            filters.append(f"afade=t=in:st=0:d={s['fadeIn']:.8f}")
        if s["fadeOut"]:
            filters.append(f"afade=t=out:st={s['sec']-s['fadeOut']:.8f}:d={s['fadeOut']:.8f}")
    return ",".join(filters + [f"apad=whole_len={samples}", f"atrim=end_sample={samples}", "asetpts=N/SR/TB"])


def decode_args(s):
    # Seek to the selected window. Small post-roll lets the demuxer release B frames.
    return [*MEDIA_INPUT, "-threads", "3", "-ss", f"{s['a']:.9f}", "-t", f"{s['b']-s['a']+.25:.9f}", "-i", s["src"]["path"]]


def make_segment(s, plan, target, check):
    args = decode_args(s)
    args += ["-map", f"0:{s['src']['vi']}", "-an",
             "-map_metadata", "-1", "-map_chapters", "-1",
             "-vf", picture_filters(s, plan),
             "-c:v", "libx264", "-threads:v", "6", "-bf", "0", "-pix_fmt", "yuv420p", "-crf", plan["crf"],
             "-preset", "veryfast" if plan["crf"] > 15 else "fast", "-fps_mode", "cfr", "-r", plan["rate"],
             "-video_track_timescale", plan["rate"].numerator, target]
    process(args, timeout=max(120, s["sec"]*50), check=check, capture=False)
    info = probe(target)
    if not info["video"] or abs(info["duration"]*plan["fps"]-s["n"]) > .51:
        raise ValueError("该片段没有足够的可读视频帧，请调整入点或出点。")


def make_sound(plan, root, lane, check, advance):
    """Write each lane separately. Padding after atempo can stall interleaved muxing
    on some FFmpeg versions. Here every edit occupies a precise PCM sample range."""
    raw = root/f"{lane}.pcm"
    with raw.open("xb") as writer:
        for i, s in enumerate(plan[lane]):
            check()
            if s["start"] < plan["frames"] and s["vol"] and s["src"]["audio"]:
                start = sample_count(plan, s["start"])
                stop = sample_count(plan, min(s["start"]+s["n"], plan["frames"]))
                part = root/f"{lane}{i}.pcm"
                process([*decode_args(s), "-map", "0:a:0", "-af", sound_filters(s, stop-start),
                         "-f", "s16le", "-ac", "2", "-ar", RATE, part],
                        timeout=max(90, 6*s["sec"]), check=check, capture=False)
                if part.stat().st_size > (stop-start)*4:
                    raise ValueError("音轨长度异常。")
                writer.seek(start*4)
                with part.open("rb") as reader:
                    shutil.copyfileobj(reader, writer, 1024*1024)
                part.unlink()
            if lane == "sounds":
                advance(len(plan["clips"])+i+1)
        writer.truncate(sample_count(plan, plan["frames"])*4)
    return ["-f", "s16le", "-ar", RATE, "-ac", 2, "-i", raw]


def render(plan, temp, check=lambda: None, advance=lambda _: None):
    """Encode picture once. Concat constant-layout streams, mix PCM, encode AAC once."""
    temp = Path(temp)
    temp.mkdir(parents=True, exist_ok=True)
    final = temp / f"cut_{uuid4().hex}.mp4"
    with tempfile.TemporaryDirectory(prefix="edit_", dir=temp) as tmp:
        root = Path(tmp)
        listing = root/"concat.txt"
        parts = ["ffconcat version 1.0"]
        for i, s in enumerate(plan["clips"]):
            check()
            file = root/f"seg{i:03d}.mov"
            try:
                make_segment(s, plan, file, check)
            except ValueError as exc:
                raise ValueError(f"主轨第 {i+1} 段 · {s['src']['path'].name} · {exc}") from exc
            parts += ["file "+file.name, f"duration {s['sec']:.9f}"]
            advance(i+1)
        listing.write_text("\n".join(parts)+"\n", encoding="ascii")
        args = ["-f", "concat", "-safe", "1", "-i", listing]
        samples = sample_count(plan, plan["frames"])
        args += make_sound(plan, root, "clips", check, advance)
        if plan["sounds"]:
            args += make_sound(plan, root, "sounds", check, advance)
            args += ["-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first:normalize=0,"
                     "alimiter=limit=0.98:level=0:latency=1[mix]", "-map", "0:v", "-map", "[mix]"]
        else:
            args += ["-map", "0:v", "-map", "1:a"]
        result = root/"program.mp4"
        args += ["-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "copy", "-video_track_timescale", plan["rate"].numerator,
                 "-c:a", "aac", "-b:a", "192k", "-ar", RATE, "-ac", 2, "-movflags", "+faststart", result]
        process(args, timeout=max(120, plan["duration"]*2), check=check, capture=False)
        info = probe(result)
        if not info["audio"] or (info["width"], info["height"]) != (plan["w"], plan["h"]) or abs(info["duration"]*plan["fps"]-plan["frames"]) > .52:
            raise ValueError("封装后的时长或画幅与时间线不符，已停止向下游传递。")
        check()
        result.replace(final)
    advance(len(plan["clips"])+len(plan["sounds"])+1)
    return final
