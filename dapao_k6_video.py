"""Stream a completed VHS clip through the installed Kandinsky 6 video SR node."""
from itertools import islice
from pathlib import Path
import logging
import shutil
import subprocess
import sys
import tempfile


def _windows(source, stride, context=4):
    """Bound memory and retain real frames on both sides of internal boundaries."""
    it = iter(source)
    left, pending = [], []
    while True:
        pending.extend(islice(it, stride + context - len(pending)))
        if not pending:
            return
        count = min(stride, len(pending))
        batch = left + pending
        # K6 clips down to 1+8k. Pad only the model input, never the encoded clip.
        batch.extend([batch[-1]] * ((1 - len(batch)) % 8))
        if len(batch) == 1:
            batch *= 9
        yield batch, len(left), count
        left = pending[:count][-context:]
        pending = pending[count:]


def _video_path(files):
    import folder_paths
    if not files or not files[1]:
        raise ValueError("未收到成片，请检查 VHS 保存节点。")
    # Last VHS file includes the mixed audio. Never select the silent intermediate.
    source = Path(files[1][-1]).resolve()
    roots = (folder_paths.get_output_directory(), folder_paths.get_temp_directory())
    if not any(source.is_relative_to(Path(root).resolve()) for root in roots):
        raise ValueError("请使用 ComfyUI 输出或临时目录内的成片。")
    if not source.is_file():
        raise FileNotFoundError(f"成片已移动，请重新保存视频后再放大。{source.name}")
    return source


def _render(source, target, process, scale, stride):
    import av
    import numpy as np
    import torch
    import comfy.model_management as mm
    exe = shutil.which("ffmpeg")
    if not exe:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    with av.open(str(source)) as container, tempfile.TemporaryFile() as log:
        stream = container.streams.video[0]
        rate = stream.average_rate or stream.base_rate
        if not rate or rate <= 0:
            raise ValueError("成片帧率无效，无法保留时间轴。")
        width, height = stream.width * scale, stream.height * scale
        audio = bool(container.streams.audio)
        logging.info("[大炮 K6] %s ×%d → %dx%d, %s fps, audio=%s", source.name, scale, width, height, rate, audio)
        command = [exe, "-nostdin", "-loglevel", "error", "-y",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s:v", f"{width}x{height}",
                   "-r", str(rate), "-i", "pipe:0", "-i", str(source),
                   "-map", "0:v:0", "-map", "1:a:0?", "-c:a", "copy",
                   "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                   "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)]
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        total = 0
        try:
            frames = (f.to_ndarray(format="rgb24") for f in container.decode(stream))
            for window, start, count in _windows(frames, stride):
                mm.throw_exception_if_processing_interrupted()
                batch = torch.from_numpy(np.stack(window)).float().div_(255)
                result = process(batch)
                if tuple(result.shape) != (len(window), height, width, 3):
                    raise RuntimeError(f"K6 输出尺寸或帧数异常 {tuple(result.shape)}")
                for frame in result[start:start + count]:
                    mm.throw_exception_if_processing_interrupted()
                    pixels = frame.mul(255).round_().clamp_(0, 255).to(device="cpu", dtype=torch.uint8)
                    proc.stdin.write(pixels.contiguous().numpy().tobytes())
                    total += 1
                del result, frame, batch
            proc.stdin.close()
            if proc.wait() or total == 0:
                raise BrokenPipeError()
        except BrokenPipeError as exc:
            log.seek(0)
            raise RuntimeError("视频编码失败 " + log.read().decode("utf8", "replace")[-1000:]) from exc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()
        if stream.frames and total != stream.frames:
            raise RuntimeError(f"视频解码不完整 {total}/{stream.frames}")
    with av.open(str(target)) as output:
        v = output.streams.video[0]
        if v.frames != total or v.average_rate != rate or bool(output.streams.audio) != audio:
            raise RuntimeError("放大后帧数、帧率或音轨不一致，已中止保存。")


class DapaoK6VideoUpscale:
    CATEGORY = "大炮工具箱/视频"
    FUNCTION = "upscale"
    RETURN_TYPES = ("VIDEO",)
    RETURN_NAMES = ("放大成片",)
    DESCRIPTION = "优先使用已保存的补帧成片。倍率跟随 Kandinsky6 放大器，按源帧率输出并复制混音。"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "sr_model": ("MODEL",),
            "sr_vae": ("K6_SR_VAE",),
            "latent_upscaler": ("K6_LATENT_UPSCALER",),
            "seed": ("INT", {"default": 42, "min": 0, "max": 0xffffffffffffffff, "control_after_generate": False}),
            "steps": ("INT", {"default": 5, "min": 2, "max": 100}),
            "overlap": ("FLOAT", {"default": 0.2, "min": 0, "max": 0.95, "step": 0.01}),
        }, "optional": {
            "original": ("VHS_FILENAMES",),
            "interpolated": ("VHS_FILENAMES",),
            "saved_clip": ("STRING", {"default": "", "tooltip": "仅供下方按钮使用。留空跟随当前成片预览，或填 output 目录下已有 MP4 的相对文件名。"}),
        }}

    def upscale(self, sr_model, sr_vae, latent_upscaler, seed, steps, overlap, original=None, interpolated=None, saved_clip=""):
        import nodes
        import folder_paths
        from comfy_api.latest import InputImpl
        if interpolated is not None or original is not None:
            source = _video_path(interpolated if interpolated is not None else original)
        else:
            base = Path(folder_paths.get_output_directory()).resolve()
            source = (base / saved_clip).resolve()
            if not source.is_relative_to(base) or source.suffix.lower() != ".mp4" or not source.is_file():
                raise ValueError("找不到指定的 MP4，请核对 output 目录内的文件名。")
        cls = nodes.NODE_CLASS_MAPPINGS.get("Kandinsky6VSRUpscale")
        if cls is None:
            raise RuntimeError("需要已安装的 kandinsky6-sr 视频放大节点。")
        match = sys.modules[cls.__module__].latent_upscaler_for_scale
        scales = [n for n in (2, 4) if match(latent_upscaler.module, n) is not None]
        if len(scales) != 1:
            raise ValueError("请用 Kandinsky6 放大器加载单一的 2x 或 4x 倍率。")
        scale = scales[0]
        engine = cls()

        def process(batch):
            # 24 is the model's internal sampling rate, so every decoded frame is used.
            # Real playback timing is taken from the source by the encoder.
            return engine.upscale(sr_model, sr_vae, batch, seed, steps, 1, scale=f"{scale}x",
                                  overlap=overlap, frame_rate=24.0, target_resolution="none",
                                  latent_upscaler=latent_upscaler, use_nabla=False)[0]

        with tempfile.TemporaryDirectory(dir=folder_paths.get_temp_directory(), prefix="dapao_k6_") as tmp:
            import io
            path = Path(tmp) / "upscaled.mp4"
            _render(source, path, process, scale, 72 if scale == 2 else 32)
            return (InputImpl.VideoFromFile(io.BytesIO(path.read_bytes())),)
