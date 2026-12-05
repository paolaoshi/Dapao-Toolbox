"""Expose two local video files to the canvas without rendering a comparison on queue."""
from pathlib import Path
from uuid import uuid4

import folder_paths


VIDEO_TYPES = "VHS_VIDEOINFO,VHS_FILENAMES,VIDEO"
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".ogv"}


def media_record(path):
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError("对比输入需要一个存在的视频文件")
    for kind in ("input", "output", "temp"):
        root = Path(folder_paths.get_directory_by_type(kind)).resolve()
        if path.is_relative_to(root):
            return {"type": kind, "subfolder": path.relative_to(root).parent.as_posix()
                    if path.parent != root else "", "filename": path.name}
    raise ValueError("视频对比使用 ComfyUI 的 input、output 或 temp 目录内的文件")


def describe(value, edge, prompt):
    if value is None:
        return None
    if isinstance(value, dict) and "source_fps" in value:
        source = prompt[edge[0]]["inputs"].get("video")
        if isinstance(source, list):
            source = prompt[source[0]]["inputs"].get("value")
        if not isinstance(source, str):
            raise ValueError("此视频信息未提供源文件，可连接原生 VIDEO 或 VHS 文件名输出")
        return media_record(folder_paths.get_annotated_filepath(source))
    if isinstance(value, (list, tuple)) and len(value) == 2:
        for file in reversed(value[1]):
            if Path(file).suffix.lower() in VIDEO_EXTENSIONS:
                return media_record(file)
        raise ValueError("上游 Video Combine 没有输出视频文件")
    target = Path(folder_paths.get_temp_directory()) / f"dapao_compare_{uuid4().hex}.mp4"
    value.save_to(str(target))
    return media_record(target)


class DapaoVideoCompare:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "compare"
    RETURN_TYPES = ()
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}, "optional": {
            "original": (VIDEO_TYPES, {"display_name": "A · 原视频"}),
            "generated": (VIDEO_TYPES, {"display_name": "B · 生成视频"}),
        }, "hidden": {"prompt": "PROMPT", "unique_id": "UNIQUE_ID"}}

    def compare(self, prompt, unique_id, original=None, generated=None):
        edges = prompt[str(unique_id)]["inputs"]
        media = [describe(value, edges.get(slot), prompt)
                 for slot, value in (("original", original), ("generated", generated))]
        return {"ui": {"comparison": media}, "result": ()}
