"""Time-based, bounded, silent 24 fps reader for a native LoadVideo upload."""
import math
import json

import av
import numpy as np
import torch


AUTO = "按原片切镜 · 自动"
WHOLE = "整段生成 · 不切镜"


def shot_boundaries(images):
    """Detect persistent, widespread changes. Ignore narrow subtitle and timecode bands."""
    count, h, w, _ = images.shape
    if count < 32:
        return [0, count]
    # Sampling a fixed small grid bounds the detector's CPU and memory cost.
    y = np.linspace(round(h * .08), round(h * .82) - 1, 40).astype('int64')
    x = np.linspace(round(w * .035), round(w * .965) - 1, 64).astype('int64')
    thumb = images.detach().cpu().numpy()[:, y[:,None], x[None,:], :3]
    delta = np.abs(np.diff(thumb, axis=0)).mean(axis=-1)
    change = np.r_[0.0, delta.mean(axis=(1,2))]
    spread = np.r_[0.0, (delta > .060).mean(axis=(1,2))]
    candidates = []
    for i in range(16, count-15):
        value = change[i]
        if value < .090 or spread[i] < .40:
            continue
        if value < change[i-3:i+4].max() or value < 3.2 * np.median(change[i-10:i+11]):
            continue
        # A one-frame flash changes the next frame back again.
        if np.abs(thumb[i+2]-thumb[i-3]).mean() < .62*value:
            continue
        if candidates and i-candidates[-1] < 16:
            if change[candidates[-1]] < value:
                candidates[-1]=i
        else:
            candidates.append(i)
    return [0, *candidates, count]


def closeup_flags(pieces):
    """Estimate framing locally. No identity model, tracking, or saved crops."""
    absent = [False] * len(pieces)
    try:
        import cv2
        detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        if detector.empty():
            return absent
    except (ImportError, OSError, AttributeError):
        return absent
    def tight(frame):
        h, w = frame.shape[:2]
        ratio = 320 / max(h, w)
        h, w = round(h * ratio), round(w * ratio)
        if min(h, w) < 95:
            return False
        scaled = cv2.resize(frame.numpy(), (w, h), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(np.uint8(np.clip(scaled * 255 + .5, 0, 255)), cv2.COLOR_RGB2GRAY)
        g = cv2.equalizeHist(g)
        dx, dy = (60,104) if w >= h else (104,60)
        g = cv2.copyMakeBorder(g, dy, dy, dx, dx, cv2.BORDER_REPLICATE)
        found = detector.detectMultiScale(g, 1.06, 5, minSize=(58,58))
        sizes = [max(a,b) for x,y,a,b in found if dx < x+a/2 < dx+w and dy < y+b/2 < dy+h]
        return bool(len(sizes) == 1 and sizes[0] >= max(.80 * min(h,w), .45 * max(h,w)))
    try:
        return [sum(tight(clip[int(len(clip)*f)]) for f in (.2,.5,.8)) >= 2 for clip in pieces]
    except cv2.error:
        return absent


class DapaoWhitePrevisClip:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "extract"
    RETURN_TYPES = ("IMAGE", "INT", "BOOLEAN")
    RETURN_NAMES = ("镜头画面 · 24 fps", "镜头帧数", "单人脸部大特写")
    OUTPUT_IS_LIST = (True, True, True)
    DESCRIPTION = ("只解码需要的时间范围，先缩放再收集到内存。保留原比例，忽略声音。"
                   "到片尾自动截短，不足 2 秒请换片段。参考清晰度不改变输出画幅。")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "video": ("VIDEO", {"display_name":"原片"}),
            "start": ("FLOAT", {"default":0.0,"min":0.0,"max":86400.0,"step":0.01,"display_name":"从第几秒开始"}),
            "max_seconds": ("FLOAT", {"default":30.0,"min":2.0,"max":30.0,"step":0.1,"display_name":"最多取几秒"}),
            "reference_mp": ("FLOAT", {"default":0.52,"min":0.10,"max":1.0,"step":0.01,"display_name":"参考画面 MP"}),
            "long_mp": ("FLOAT", {"default":0.25,"min":0.10,"max":1.0,"step":0.01,"display_name":"超过 15 秒参考 MP"}),
        }, "optional": {"shot_mode": ([AUTO, WHOLE], {"default":AUTO,"display_name":"生成方式",
                   "tooltip":"自动只在明显硬切点分镜。每镜单独生成，按原始帧数合并。镜头较多时会增加耗时。"}),
           "protect_closeups": ("BOOLEAN", {"default":True,"display_name":"大特写保护",
                   "tooltip":"自动切镜时用本机 OpenCV 粗估单人正面大特写。关闭则沿用普通构图指令。不会保存人脸图或身份数据。"})}}

    def extract(self, video, start, max_seconds, reference_mp=0.52, long_mp=0.25, shot_mode=AUTO, protect_closeups=True):
        images, count = self.read(video, start, max_seconds, reference_mp, long_mp)
        cuts = shot_boundaries(images) if shot_mode == AUTO else [0, count]
        pieces = [images[a:b] for a,b in zip(cuts,cuts[1:])]
        lengths = [int(len(x)) for x in pieces]
        summary = {"mode":shot_mode, "start":start, "fps":24, "total":count, "frames":lengths, "cuts":cuts[1:-1]}
        flags = closeup_flags(pieces) if protect_closeups and shot_mode == AUTO else [False] * len(pieces)
        summary["closeups"] = [i+1 for i,flag in enumerate(flags) if flag]
        text = json.dumps(summary, ensure_ascii=False)
        print("[DapaoWhitePrevisClip] " + text)
        return {"ui":{"text":[text]}, "result":(pieces, lengths, flags)}

    def read(self, video, start, max_seconds, reference_mp=0.52, long_mp=0.25):
        import comfy.model_management as mm
        if not (0 <= start <= 86400 and 2 <= max_seconds <= 30):
            raise ValueError("请检查开始秒，选段时长为 2 至 30 秒。")
        if not (0.1 <= reference_mp <= 1 and 0.1 <= long_mp <= 1):
            raise ValueError("参考画面请使用 0.10 至 1.00 MP。")
        available = float(video.get_duration()) - start
        base = float(getattr(video, "get_active_trim_window", lambda: (0, 0))()[0])
        offset = base + start
        source = video.get_stream_source()
        with av.open(source, mode="r") as file:
            if not file.streams.video:
                raise ValueError("没有找到可用的视频轨道。")
            stream = file.streams.video[0]
            tb = float(stream.time_base)
            origin = (stream.start_time or 0) * tb
            if stream.duration is not None and stream.duration > 0:
                available = min(available, stream.duration * tb - offset)
            count = round(min(max_seconds, available) * 24)
            if count < 48:
                raise ValueError("白模预演至少需要 2 秒画面，请把开始时间往前调或换一段视频。")
            pixels = (long_mp if count > 360 else reference_mp) * 1_000_000
            fps = float(stream.average_rate or stream.guessed_rate or 24)
            if offset > 0:
                file.seek(math.floor((origin + offset) / tb), stream=stream, backward=True)
            # For each 24 Hz output tick, use the decoded frame whose PTS interval contains it.
            # Rescale only the selected frames, preserving rotation and the source time base.
            pos = 0
            batch = None
            previous = None
            prev_t = -math.inf

            def push_until(frame, stop):
                nonlocal pos, batch
                stop = min(count, max(0, stop))
                if stop <= pos:
                    return
                rot = int(round(getattr(frame, "rotation", 0) / 90.0)) % 4
                if batch is None:
                    sar = float(stream.sample_aspect_ratio or 1)
                    ar = frame.width * (sar if sar > 0 else 1) / frame.height
                    if rot % 2:
                        ar = 1 / ar
                    w = max(2, round(math.sqrt(pixels * ar) / 2) * 2)
                    h = max(2, round(math.sqrt(pixels / ar) / 2) * 2)
                    if min(w, h) < 32 or max(w,h) > 4096:
                        raise ValueError("原片比例过于狭长，请先裁成常规画幅。")
                    batch = np.empty((count, h, w, 3), dtype=np.uint8)
                h, w = batch.shape[1:3]
                if rot % 2:
                    h,w = w,h
                rgb = frame.to_ndarray(format="rgb24", width=w, height=h)
                batch[pos:stop] = np.rot90(rgb, rot) if rot else rgb
                pos = stop

            for index, frame in enumerate(file.decode(stream)):
                if index % 12 == 0:
                    mm.throw_exception_if_processing_interrupted()
                t = (float(frame.time) - origin if frame.time is not None else index / fps) - offset
                if t <= prev_t:
                    continue
                boundary = math.ceil(24 * t - 1e-6)
                if boundary > pos:
                    push_until(frame if previous is None else previous, boundary)
                    if pos >= count:
                        break
                previous, prev_t = frame, t
            if pos < count and previous is not None:
                end = prev_t + (getattr(previous, "duration", 0) or 0) * tb
                if end <= prev_t:
                    end = prev_t + 1 / fps
                push_until(previous, round(end * 24))
            if pos < 48:
                raise ValueError("选段可解码画面不足 2 秒，请检查视频和开始时间。")
            if count - pos > max(2, math.ceil(24 / fps)):
                raise ValueError(f"视频中途停止解码，只读取到 {pos/24:.2f} 秒，请检查原片或缩短选段。")
            return torch.from_numpy(batch[:pos]).float().div_(255.0), pos


NODE_CLASS_MAPPINGS = {"DapaoWhitePrevisClip": DapaoWhitePrevisClip}
NODE_DISPLAY_NAME_MAPPINGS = {"DapaoWhitePrevisClip": "大炮白模选段 · 轻量读取"}
