"""Ref2VA adapter for Dapao-Toolbox. Mie-Tela owns the schema and the normal sampling paths."""

from pathlib import Path
from types import FunctionType, SimpleNamespace
import logging

import numpy as np
import torch
import nodes
from comfy_api.latest import io


_SOURCE = "MieTelaRef2VASamplerV2"
_NODE = "DapaoTelaRef2VASamplerV2"
_NAME = "Tela H3 · 多视频参考采样器 V2"
_WORKER = Path(__file__).resolve().with_name("dapao_tela_worker.py")
_COMPAT = "当前 Mie-Tela 接口与工具箱多视频适配不匹配，请暂时只用一路视频并检查适配版本。"
_BASE = nodes.NODE_CLASS_MAPPINGS.get(_SOURCE, io.ComfyNode)
_LOG = logging.getLogger(__name__)


def _local_call(fn, **dependencies):
    """Bind only this invocation's dependencies, without touching the upstream module."""
    if not isinstance(fn, FunctionType) or not dependencies.keys() <= set(fn.__code__.co_names):
        raise RuntimeError(_COMPAT)
    local = FunctionType(fn.__code__, {**fn.__globals__, **dependencies}, fn.__name__, fn.__defaults__, fn.__closure__)
    local.__kwdefaults__ = fn.__kwdefaults__
    return local


def _components(video, index, include_audio):
    if not callable(getattr(video, "get_components", None)):
        raise ValueError(f"参考视频 {index} 需要连接 ComfyUI 的 VIDEO 输出。")
    parts = video.get_components()
    frames = parts.images
    if not isinstance(frames, torch.Tensor) or frames.ndim != 4 or frames.shape[-1] != 3 or min(frames.shape[1:3]) < 1:
        raise ValueError(f"参考视频 {index} 需要有效的 RGB 帧。")
    if include_audio and parts.audio is not None:
        raise ValueError("多路参考视频只取画面。将 Video Audio 设为 Ignore，声音单独连接。")
    return parts


def _multi_execute(original, model, prompt, samples, refs, options, sampling):
    videos = refs["reference_video"]
    if len(videos) not in (2, 3):
        raise ValueError("多视频需要 2 或 3 路 VIDEO，单视频请直接连接。")
    if sampling.get("start_from", "empty latent") != "empty latent" or (
            not sampling.get("denoise", 1.0) and sampling.get("sigmas") is None):
        raise ValueError("多视频只支持从 empty latent 开始生成，降噪强度需大于 0。")
    execute = getattr(original.execute, "__func__", None)
    sample = getattr(execute, "__globals__", {}).get("sample_h3")
    generate = getattr(sample, "__globals__", {}).get("generate_latent")
    deps = getattr(generate, "__globals__", {})
    run_output = deps.get("run_output_process")
    resample = deps.get("video_at_h3_fps")
    if not callable(run_output) or not callable(resample) or not _WORKER.is_file():
        raise RuntimeError(_COMPAT)

    include = refs.get("include_guide_audio", True)
    first = _components(videos[0], 1, include)
    # Upstream serializes the first guide normally, including all its regular validation.
    refs = {**refs, "reference_video": SimpleNamespace(get_components=lambda: first), "include_guide_audio": False}

    def run_multi(command, output, *args, **kwargs):
        if len(command) != 4 or Path(command[1]).name != "latent_worker.py":
            raise RuntimeError(_COMPAT)
        work = Path(command[2]).parent
        extra = []
        for i, video in enumerate(videos[1:], 2):
            parts = _components(video, i, include)
            try:
                frames = resample(parts)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"参考视频 {i} 无效，转为 24 fps 后至少需 5 帧。{exc}") from exc
            path = work / f"dapao-guide-{i}.npy"
            rgb = (frames.detach().cpu().clamp(0, 1) * 255).byte().contiguous()
            np.save(path, rgb.numpy(), allow_pickle=False)
            extra.append(str(path))
        _LOG.info("[Tela H3] 多视频独立进程，guide_count=%d，视频伴音关闭", len(videos))
        return run_output([command[0], "-B", str(_WORKER), *command[1:], *extra], output, *args, **kwargs)

    # Use the one-shot path for multiple guides only. Keep the original preparation,
    # output transfer, cancellation, progress, preview and temporary-directory cleanup.
    generate_local = _local_call(generate, try_resident_task=lambda *a, **kw: False, run_output_process=run_multi)
    sample_local = _local_call(sample, generate_latent=generate_local)
    return _local_call(execute, sample_h3=sample_local)(original, model, prompt, samples, refs, options, **sampling)


class DapaoTelaRef2VASamplerV2(_BASE):
    @classmethod
    def define_schema(cls):
        schema = nodes.NODE_CLASS_MAPPINGS[_SOURCE].define_schema()
        schema.node_id = _NODE
        schema.display_name = _NAME
        schema.category = "大炮工具箱/Tela H3"
        return schema

    @classmethod
    def execute(cls, model, prompt, samples, references=None, options=None, **sampling):
        original = nodes.NODE_CLASS_MAPPINGS[_SOURCE]
        if not isinstance((references or {}).get("reference_video"), (list, tuple)):
            return original.execute(model, prompt, samples, references, options, **sampling)
        return _multi_execute(original, model, prompt, samples, references, options, sampling)


NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
if _BASE is not io.ComfyNode:
    NODE_CLASS_MAPPINGS[_NODE] = DapaoTelaRef2VASamplerV2
    NODE_DISPLAY_NAME_MAPPINGS[_NODE] = _NAME
else:
    _LOG.warning("[Tela H3] 未找到已加载的 MieTelaRef2VASamplerV2，本次跳过多视频采样器。")
