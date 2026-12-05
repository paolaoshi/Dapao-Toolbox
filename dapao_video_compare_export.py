"""Export the displayed side-by-side or stacked pair on an explicit user click."""
import asyncio
import json
import math
import shutil
from pathlib import Path
from uuid import uuid4

from aiohttp import web
import folder_paths
from server import PromptServer

from .dapao_video_compare import VIDEO_EXTENSIONS


def local_video(record):
    if not isinstance(record, dict) or record.get("type") not in ("input", "output", "temp"):
        raise ValueError("视频来源无效")
    root = Path(folder_paths.get_directory_by_type(record["type"])).resolve()
    path = (root / record.get("subfolder", "") / record["filename"]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file():
        raise ValueError("视频文件不可用")
    return path


async def run_program(command, timeout):
    proc = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise ValueError(err.decode(errors="replace").strip()[-350:] or "视频导出失败")
    return out


async def probe(file):
    data = await run_program(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                              "-of", "json", str(file)], 20)
    info = json.loads(data)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError("输入文件没有视频轨")
    return video, float(info["format"]["duration"]), any(s["codec_type"] == "audio" for s in info["streams"])


@PromptServer.instance.routes.post("/dapao/video-compare/export")
async def export_pair(request):
    output = None
    try:
        body = await request.json()
        mode = body["mode"]
        if mode not in ("horizontal", "vertical"):
            raise ValueError("请选择左右或上下排列")
        files = [local_video(body[key]) for key in ("a", "b")]
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise ValueError("未找到本机 FFmpeg / ffprobe")
        tracks = await asyncio.gather(*(probe(path) for path in files))
        end = min(track[1] for track in tracks)
        if not math.isfinite(end) or end <= 0:
            raise ValueError("无法读取共同片长")
        axis = "height" if mode == "horizontal" else "width"
        side = max(2, min(1080, tracks[0][0][axis]) // 2 * 2)
        size = f"-2:{side}" if mode == "horizontal" else f"{side}:-2"
        stack = "hstack" if mode == "horizontal" else "vstack"
        graph = [f"[{i}:v:0]scale={size},setsar=1,setpts=PTS-STARTPTS[v{i}]" for i in range(2)]
        graph.append(f"[v0][v1]{stack}=inputs=2:shortest=1[v]")
        audio = [f"[{i}:a:0]" for i, track in enumerate(tracks) if track[2]]
        if audio:
            graph.append("".join(audio) + f"amix=inputs={len(audio)}:duration=longest[a]")
        output = Path(folder_paths.get_temp_directory()) / f"compare_{uuid4().hex}.mp4"
        args = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(files[0]), "-i", str(files[1]),
                "-filter_complex", ";".join(graph), "-map", "[v]"]
        if audio:
            args += ["-map", "[a]", "-c:a", "aac"]
        await run_program(args + ["-t", str(end), "-c:v", "libx264", "-preset", "veryfast",
                                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)], 900)
        return web.json_response({"type": "temp", "subfolder": "", "filename": output.name})
    except (ValueError, TypeError, KeyError, OSError, asyncio.TimeoutError) as exc:
        if output:
            output.unlink(missing_ok=True)
        return web.json_response({"error": str(exc) or "导出超时"}, status=400)
