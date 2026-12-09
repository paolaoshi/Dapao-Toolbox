"""Prepare a native Comfy video for a time-aligned, 24 fps H3 edit."""
import math
from .dapao_segment_plan import SMART, TIMED, SEMANTIC, DIRECT, MANUAL, explicit_windows, windows

import torch
import torch.nn.functional as F


class DapaoVideoEditSettings:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "prepare"
    RETURN_TYPES = ("IMAGE", "INT", "AUDIO", "INT", "INT", "INT", "DAPAO_SEGMENT_PLAN")
    RETURN_NAMES = ("选区画面", "选区帧数", "同期原声", "输出宽", "输出高", "段数", "切段计划")

    @classmethod
    def INPUT_TYPES(cls):
        number = {"default": 0.0, "min": 0.0, "max": 86400.0, "step": 0.01}
        return {"required": {
            "video": ("VIDEO", {"display_name": "原生视频"}),
            "start": ("FLOAT", {**number, "display_name": "开始秒"}),
            "end": ("FLOAT", {**number, "display_name": "结束秒（0 到片尾）"}),
            "size_mode": (["指定宽度·跟随原比例", "指定宽高", "百万像素·跟随原比例", "原片尺寸"], {"display_name": "尺寸模式"}),
            "width": ("INT", {"default": 480, "min": 32, "max": 8192, "step": 2, "display_name": "目标宽"}),
            "height": ("INT", {"default": 768, "min": 32, "max": 8192, "step": 2, "display_name": "目标高"}),
            "megapixels": ("FLOAT", {"default": 0.5, "min": 0.01, "max": 32.0, "step": 0.01, "display_name": "百万像素"}),
            "fit": (["完整画面·补黑边", "铺满画布·居中裁切"], {"display_name": "画幅不同时"}),
            "single_seconds": ("FLOAT", {"default": 15.0, "min": 1.0, "max": 15.0, "step": 0.5, "display_name": "按时长模式上限（秒）"}),
        }, "optional": {"segment_mode": ([TIMED, DIRECT, MANUAL, SMART, SEMANTIC], {"display_name": "分段方式"}), "cut_text": ("STRING", {"default": "", "display_name": "手动切点（选区秒，逗号分隔）"})}}

    def prepare(self, video, start, end, size_mode, width, height, megapixels, fit, single_seconds, segment_mode=TIMED, cut_text=""):
        total = video.get_duration()
        stop = min(total, end) if end else total
        if stop <= start:
            raise ValueError(f"选区为空。片长 {total:.3f} 秒，请检查开始秒和结束秒。")
        if segment_mode in (DIRECT, MANUAL):
            explicit_windows(max(1, round((stop - start) * 24)), segment_mode, cut_text)
        clip = video.as_trimmed(start, stop - start, strict_duration=False)
        if clip is None:
            raise ValueError("当前视频无法读取指定区间")
        c = clip.get_components()
        images = c.images
        frames, sh, sw, _ = images.shape
        if not frames:
            raise ValueError("所选时间区间没有可解码的视频帧")
        if size_mode == "原片尺寸":
            width, height = sw, sh
        elif size_mode == "百万像素·跟随原比例":
            width = math.sqrt(megapixels * 1_000_000 * sw / sh)
            height = width * sh / sw
        elif size_mode == "指定宽度·跟随原比例":
            height = width * sh / sw
        w, h = (max(2, round(v / 2) * 2) for v in (width, height))
        count = max(1, round((stop - start) * 24))
        scale = (max if fit.startswith("铺满") else min)(w / sw, h / sh)
        rw, rh = max(1, round(sw * scale)), max(1, round(sh * scale))
        # Allocate once and resample small batches to bound transient memory.
        out = images.new_zeros((count, h, w, 3))
        for first in range(0, count, 8):
            indices = torch.arange(first, min(first + 8, count), device=images.device)
            indices = (indices * (float(c.frame_rate) / 24)).long().clamp(max=frames - 1)
            batch = images[indices, :, :, :3].movedim(-1, 1)
            resized = F.interpolate(batch, size=(rh, rw), mode="bilinear", align_corners=False, antialias=True).movedim(1, -1)
            x, y = max(0, (rw-w)//2), max(0, (rh-h)//2)
            dx, dy = max(0, (w-rw)//2), max(0, (h-rh)//2)
            cw, ch = min(w,rw), min(h,rh)
            out[first:first+len(batch), dy:dy+ch, dx:dx+cw] = resized[:, y:y+ch, x:x+cw]
        audio = c.audio
        if audio is None:
            audio = {"sample_rate": 48000, "waveform": torch.zeros(1, 1, count * 2000)}
        else:
            samples = round(count * audio["sample_rate"] / 24)
            wave = audio["waveform"][..., :samples]
            audio = {**audio, "waveform": F.pad(wave, (0, samples-wave.shape[-1]))}
        plan = windows(out, single_seconds, segment_mode, cut_text)
        motion = []
        if segment_mode == SEMANTIC and len(plan) > 1:
            small = out[:, ::max(1,h//32), ::max(1,w//48), :].detach()
            motion = [0.0] + (small[1:] - small[:-1]).abs().mean((1,2,3)).cpu().tolist()
        return out, count, audio, w, h, len(plan), {"windows": plan, "mode": segment_mode, "offset": start, "motion": motion}
