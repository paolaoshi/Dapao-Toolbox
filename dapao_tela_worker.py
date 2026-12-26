"""One-shot H3 ABI 5 adapter used only by DapaoTelaRef2VASamplerV2."""

from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import sys
from types import FunctionType


def load_worker(script):
    path = Path(script).resolve()
    if path.name != "latent_worker.py" or not path.is_file():
        raise RuntimeError("找不到 Mie-Tela 原始 latent_worker.py。")
    spec = importlib.util.spec_from_file_location("_dapao_tela_worker_base", path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    return worker


def render_multi(worker, job, output, extra_paths, *, session=None):
    if len(extra_paths) not in (1, 2) or not isinstance(job.get("guide"), str) or job.get("guide_sound"):
        raise ValueError("多视频采样需要 2 或 3 路独立视频，声音须单独连接。")
    render = worker.render
    if "populate_media" not in render.__code__.co_names:
        raise RuntimeError("当前 Mie-Tela 工作进程接口已变化，请检查工具箱多视频适配。")

    with ExitStack() as buffers:
        def populate(inputs, abi, guide, fps, guide_sound, guide_rate, sound, sound_rate, audio_refs=()):
            if abi != 5:
                raise ValueError(f"多视频采样需要 Tela H3 ABI 5，当前 ABI {abi}。")
            if guide is None or guide_sound is not None or fps != 24:
                raise ValueError("多视频采样需要 24 fps 的独立画面，声音需单独连接。")
            arrays = [guide, *(worker.mapped_input(path, buffers) for path in extra_paths)]
            videos = (worker.GuideVideoV5 * len(arrays))()
            for index, array in enumerate(arrays):
                if (array.ndim != 4 or array.shape[-1] != 3 or array.shape[0] < 5 or min(array.shape[1:3]) <= 0
                        or array.dtype != "uint8" or not array.flags.c_contiguous):
                    raise ValueError(f"参考视频 {index + 1} 需要至少 5 帧连续的 RGB 画面。")
                n, h, w = array.shape[:3]
                videos[index] = worker.GuideVideoV5(array.ctypes.data_as(worker.RGB), n, w, h, fps)
            inputs.guides = videos
            inputs.guide_count = len(videos)
            worker.populate_media(inputs, abi, None, fps, None, 0, sound, sound_rate, audio_refs)
            sizes = ",".join(f"{v.width}x{v.height}x{v.frames}" for v in videos)
            print(f"render_settings guide_count={inputs.guide_count} guides={sizes} fps=24 "
                  f"sheet_count={inputs.sheet_count} audio_ref_count={inputs.audio_ref_count} worker=dapao",
                  file=sys.stderr, flush=True)

        # Only this call sees the multi-guide binder. The upstream module stays unmodified.
        local = FunctionType(render.__code__, {**render.__globals__, "populate_media": populate},
                             render.__name__, render.__defaults__, render.__closure__)
        local.__kwdefaults__ = render.__kwdefaults__
        return local(job, output, session=session)


if __name__ == "__main__":
    script, config, output, *extra = sys.argv[1:]
    render_multi(load_worker(script), json.loads(Path(config).read_text(encoding="utf-8")), output, extra)
