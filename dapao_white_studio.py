"""White previs inputs and optional local SAM 3.1 object tinting."""
import json
from pathlib import Path
import re
import weakref

import folder_paths
import numpy as np
from PIL import Image, ImageOps
import torch
import torch.nn.functional as F
from comfy import model_management as mm

MODES = ["视频转白模", "图片转白模", "文字转白模"]
# Old saved canvases and API prompts can still carry the original labels.
LEGACY_MODES = {"图片动起来": MODES[1], "文字生成": MODES[2]}


def canonical_mode(mode):
    return LEGACY_MODES.get(mode, mode) if isinstance(mode, str) else mode


MODEL = "sam3.1_multiplex_fp16.safetensors"
DEFAULT_MOTION = "保持原图构图和物体关系，镜头缓慢推进，主体自然小幅运动。"


def image_paths(files):
    items = json.loads(files or "[]")
    if not isinstance(items, list) or not 1 <= len(items) <= 3:
        raise ValueError("图片转白模需要 1 至 3 张图。请点击「上传首图」或将图片拖入入口。")
    root = Path(folder_paths.get_input_directory()).resolve()
    out = []
    for item in items:
        if not isinstance(item, str) or item.startswith(("/", "\\")) or ":" in item or ".." in Path(item).parts:
            raise ValueError("请选择本地上传的参考图。")
        path = (root / item).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("找不到参考图，请重新上传。")
        out.append(path)
    return out


class DapaoWhiteSource:
    CATEGORY = "🍭大炮工具箱/视频"
    DESCRIPTION = ("三种方式都生成白模视频。视频转白模可直接上传原片。"
                   "图片转白模会参考首图构图，其他两张图选填，动作留空时缓慢推进。"
                   "文字转白模使用下方文字描述，可单独开启文字优化。")
    RETURN_TYPES = ("BOOLEAN","BOOLEAN","STRING","INT","INT","IMAGE","IMAGE","IMAGE")
    RETURN_NAMES = ("视频模式","图片模式","图片动作","宽","高","图 1","图 2","图 3")
    FUNCTION = "select"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "mode": (MODES,{"default":MODES[0],"display_name":"生成方式"}),
            "files": ("STRING",{"default":"[]","dynamicPrompts":False}),
            "motion": ("STRING",{"default":"","dynamicPrompts":False}),
            "width": ("INT",{"forceInput":True,"display_name":"文生宽"}),
            "height": ("INT",{"forceInput":True,"display_name":"文生高"})}}

    @classmethod
    def VALIDATE_INPUTS(cls, mode):
        # Check only this field ourselves so the combo advertises exactly three choices.
        if mode is None or canonical_mode(mode) in MODES:
            return True
        return "请选择视频转白模、图片转白模或文字转白模。"

    @classmethod
    def IS_CHANGED(cls,mode,files,**kwargs):
        mode = canonical_mode(mode)
        if mode!=MODES[1]:
            return mode
        return tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in image_paths(files))

    def select(self,mode,files,motion,width,height):
        mode = canonical_mode(mode)
        if mode not in MODES:
            raise ValueError("请选择视频转白模、图片转白模或文字转白模。")
        refs, script = [], ""
        if mode == MODES[1]:
            for p in image_paths(files):
                with Image.open(p) as im:
                    if im.width*im.height > 65000000:
                        raise ValueError("参考图过大，请先缩小图片。")
                    img = ImageOps.exif_transpose(im).convert("RGB")
                    img.thumbnail((1536,1536),Image.Resampling.LANCZOS)
                    refs.append(torch.from_numpy(np.array(img)).float().div_(255)[None])
            h,w = refs[0].shape[1:3]
            scale = max(width,height)/max(h,w)
            width,height = [max(128,round(dim*scale/32)*32) for dim in (w,h)]
            tags = ", ".join(f"<Image {i+1}>" for i in range(len(refs)))
            script = (f"Use {tags} as spatial and subject references. Preserve the first image's composition. "
                      "Render all elements as white clay from the very first frame. " + (motion.strip() or DEFAULT_MOTION))
        return (mode==MODES[0],mode==MODES[1],script,width,height,*(refs+[None]*(3-len(refs))))


def parse_rules(text):
    spec = json.loads(text or "{}")
    if not spec.get("enabled"):
        return [],1
    items = spec.get("items") or []
    if not 1 <= len(items) <= 8:
        raise ValueError("分色开启时请添加 1 至 8 个元素，或关闭分色。")
    for item in items:
        if not re.fullmatch("#[A-Fa-f0-9]{6}",item.get("color","")):
            raise ValueError("请用颜色选择器设置元素颜色。")
        if item.get("mode")=="auto":
            if not item.get("query","").strip() or len(item["query"])>64 or not 0<=int(item["index"])<8:
                raise ValueError("请指定类别及从左数的序号。")
        else:
            if not item.get("anchors"):
                raise ValueError(f"请在画面上点选「{item.get('label','元素')}」，或改用按类别识别。")
            for a in item["anchors"]:
                if not a.get("points") or not any(p[2] for p in a["points"]):
                    raise ValueError("每个标记帧至少需要一个选中点。")
                if any(not(0<=x<=1 and 0<=y<=1) for x,y,_ in a["points"]):
                    raise ValueError("标记点超出画面。")
    return items,max(0.,min(1.,float(spec.get("strength",1.))))


def enhance_proxy(frame):
    # Enhance contrast for segmentation only. Very light mannequins often blend into light walls.
    try:
        import cv2
    except ImportError:
        return frame[None]
    gray = (frame[...,0].detach().cpu().clamp(0,1).numpy()*255).astype(np.uint8)
    gray = cv2.createCLAHE(clipLimit=4.,tileGridSize=(6,6)).apply(gray)
    gray = cv2.normalize(gray,None,12,244,cv2.NORM_MINMAX)
    return torch.from_numpy(gray).float().div_(255)[None,:,:,None].expand(1,-1,-1,3)


def studio_figures(image,count,model,known):
    """For low-contrast clay on a plain set, propose isolated upright silhouettes.
    Only accept a complete, non-overlapping set with at least one semantic match.
    """
    try:
        import cv2
    except ImportError:
        return []
    from comfy_extras.nodes_sam3 import SAM3_Detect
    if not known or count<2:
        return []
    h,w = image.shape[1:3]
    gray=(image[0,...,0].detach().cpu().numpy()*255).clip(0,255).astype(np.uint8)
    scale=min(1.,512/max(w,h))
    gray=cv2.resize(gray,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    edge=cv2.Canny(cv2.GaussianBlur(gray,(3,3),.8),8,22)
    closed=cv2.morphologyEx(edge,cv2.MORPH_CLOSE,np.ones((13,7),np.uint8))
    rects=[]
    for contour in cv2.findContours(closed,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
        x,y,bw,bh=cv2.boundingRect(contour)
        if .4*h*scale < bh and .13 < bw/bh < .88 and bw < w*scale*.68:
            rects.append((x/scale,y/scale,bw/scale,bh/scale))
    rects.sort()
    if len(rects)!=count or any(x+bw>rects[j+1][0] for j,(x,_,bw,_) in enumerate(rects[:-1])):
        return []
    if not any(float(mask[int(y):int(y+bh),int(x):int(x+bw)].sum())>.55*float(mask.sum())
               for mask in known for x,y,bw,bh in rects):
        return []
    boxes=[dict(x=x,y=y,width=bw,height=bh) for x,y,bw,bh in rects]
    masks=SAM3_Detect.execute(model,image,bboxes=boxes,individual_masks=True,refine_iterations=1).result[0]
    for m,(x,y,bw,bh) in zip(masks,rects):
        inside=float(m[int(y):int(y+bh),int(x):int(x+bw)].sum())
        if inside<bw*bh*.12 or inside<float(m.sum())*.75:
            return []
    return [m.cpu() for m in masks] if len(masks)==count else []


def seeds(shot,start,items,model,clip):
    from comfy_extras.nodes_sam3 import SAM3_Detect
    from nodes import CLIPTextEncode
    length,h,w = shot.shape[:3]
    grouped, cache = {}, {}
    required = {}
    for item in items:
        if item.get("mode")=="auto":
            query = item["query"].strip()
            required[query] = max(required.get(query,0),1+int(item["index"]))
    for i,item in enumerate(items):
        def put(frame,mask):
            if mask is not None and mask.any():
                grouped.setdefault(frame,{})[i] = mask.cpu()
                return True
        if item.get("mode")=="auto":
            name,rank = item["query"].strip(),int(item["index"])
            for frame in dict.fromkeys([0,length//2,length-1]):
                def search(category,contrast):
                    key = (frame,category,contrast)
                    if key not in cache:
                        cond = CLIPTextEncode().encode(clip,category)[0]
                        image = enhance_proxy(shot[frame]) if contrast else shot[frame:frame+1]
                        masks = SAM3_Detect.execute(model,image,conditioning=cond,
                                                   threshold=.16,individual_masks=True,refine_iterations=1).result[0]
                        visible = [m.cpu() for m in masks if m.any()]
                        cache[key] = sorted(visible,key=lambda m:float(m.sum(0) @ torch.arange(w,dtype=m.dtype)/m.sum()))
                    return cache[key]
                # Resolve the entire category on one frame before assigning any rank.
                # A single detection in a two-person scene is not necessarily the left one.
                aliases = {"person":("mannequin","person","human figure"),
                           "mannequin":("mannequin","person")}
                matches = []
                known = []
                for contrast in (False,True):
                    for category in aliases.get(name,(name,)):
                        found = search(category,contrast)
                        if len(found)>len(known):
                            known=found
                        if len(found)>=required[name]:
                            matches=found
                            break
                    if matches:
                        break
                if not matches and name in aliases and required[name]>1:
                    key=(frame,name,"boxes")
                    if key not in cache:
                        cache[key]=studio_figures(shot[frame:frame+1],required[name],model,known)
                    matches=cache[key]
                if matches and put(frame,matches[rank]):
                    break
        else:
            for a in item["anchors"]:
                frame = int(a["frame"])-start
                if not 0<=frame<length:
                    continue
                def points(flag):
                    return json.dumps([dict(x=round(x*(w-1)),y=round(y*(h-1))) for x,y,k in a["points"] if bool(k)==flag])
                masks = SAM3_Detect.execute(model,shot[frame:frame+1],positive_coords=points(True),
                                             negative_coords=points(False),individual_masks=True,refine_iterations=1).result[0]
                if len(masks):
                    put(frame,masks[0])
    return grouped


def _small_masks(row):
    """Subsample packed masks without unpacking the full video or resizing output."""
    data = row.numpy()
    sy = max(1, data.shape[1] // 192)
    sx = max(1, data.shape[2] * 8 // 192)
    return np.unpackbits(data[:, ::sy], axis=2, bitorder="little")[:, :, ::sx].copy()


def _iou(a, b):
    return np.count_nonzero(a & b) / max(1, np.count_nonzero(a | b))


def _independent(first):
    # A user may deliberately mark part of an object in another colour.
    area = np.count_nonzero(first, axis=(1, 2))
    return [(i,j) for i in range(len(first)) for j in range(i + 1, len(first))
            if np.count_nonzero(first[i] & first[j]) < .25 * min(area[i], area[j])]


def keep_identities(packed):
    """Keep the anchor IDs through short SAM slot collisions and swaps, within this run only."""
    if len(packed) < 2 or packed.shape[1] < 2:
        return
    prev = _small_masks(packed[0])
    pairs = _independent(prev)
    order = list(range(len(prev)))
    for t in range(1, len(packed)):
        if t % 16 == 0:
            mm.throw_exception_if_processing_interrupted()
        now = _small_masks(packed[t])[order]
        same = [_iou(p, q) for p, q in zip(prev, now)]
        # Only accept a decisive change, not left/right rank or simple proximity.
        # This also handles a visible track moving to the slot of an occluded one.
        swaps = []
        for i,j in pairs:
            if max(same[i],same[j]) > .38:
                continue
            a,b = _iou(prev[i],now[j]),_iou(prev[j],now[i])
            gain = a+b-same[i]-same[j]
            if gain > .46 and (min(a,b) > .32 or
                              (max(a,b) > .57 and (not prev[i].any() or not prev[j].any()
                                                   or not now[i].any() or not now[j].any()))):
                swaps.append((gain,i,j))
        used = set()
        for _,i,j in sorted(swaps, reverse=True):
            if i in used or j in used:
                continue
            used.update((i,j))
            order[i],order[j] = order[j],order[i]
            now[[i,j]] = now[[j,i]]
            same[i],same[j] = _iou(prev[i],now[i]),_iou(prev[j],now[j])
        if used or any(i != x for i,x in enumerate(order)):
            packed[t].copy_(packed[t,order])
        # Two initially distinct objects can collapse onto one visible silhouette.
        # Keep the continuous owner instead of letting the last colour overpaint it.
        for i,j in pairs:
            owner, lost = (i,j) if same[i] >= same[j] else (j,i)
            if same[owner] - same[lost] <= .28 or not now[lost].any():
                continue
            duplicate = _iou(now[owner],now[lost]) > .64
            # A tiny returning outline on top of the continuously visible object
            # is not evidence that the hidden one has reappeared.
            fragment = (not prev[lost].any() and same[owner] > .45 and
                        np.count_nonzero(now[lost]) < .24*np.count_nonzero(now[owner]) and
                        np.count_nonzero(now[lost] & prev[owner]) > .45*np.count_nonzero(now[lost]))
            if duplicate or fragment:
                packed[t,lost].zero_()
                now[lost].fill(0)
        prev = now


def _continuous_return(packed, back, index, others, lo, right):
    """When occlusion hides the first endpoint, require a clean track from the other side."""
    if not others or lo < 3 or right-lo < 4:
        return False
    last = _small_masks(back[0])[0]
    for t in range(right - 1, lo - 4, -1):
        cur = _small_masks(back[right-t])[0]
        if _iou(cur, last) < .5:
            return False
        layer = _small_masks(packed[t])
        if any(not layer[j].any() or np.count_nonzero(cur & layer[j]) > .12*np.count_nonzero(cur)
               for j in others):
            return False
        last = cur
    # Both short tracks must approach the same neighbourhood. Never bridge
    # a disappearance on one side to a new subject across the frame.
    old = np.argwhere(layer[index])
    new = np.argwhere(last)
    if not len(old) or not len(new):
        return False
    reach = np.maximum(np.ptp(old,axis=0), np.ptp(new,axis=0))
    return np.linalg.norm(old.mean(0)-new.mean(0)) < np.linalg.norm(reach)*.75


def recover_gaps(part, packed, model):
    """Use the next sighting to track back across a short gap. Never copy a pose."""
    from comfy.ldm.sam3.tracker import unpack_masks
    from comfy_extras.nodes_sam3 import SAM3_VideoTrack
    # Bound extra work when many small objects go in and out of view.
    budget = min(120, max(8, len(part) // 2))
    visible = packed.numpy().reshape(*packed.shape[:2],-1).any(-1)
    if visible.all():
        return
    independent = _independent(_small_masks(packed[0]))
    for i, valid in enumerate(visible.T):
        gaps = np.flatnonzero(~valid)
        if not len(gaps):
            continue
        for run in np.split(gaps, np.flatnonzero(np.diff(gaps) > 4)+1):
            lo, hi = int(run[0]), int(run[-1])
            if not lo or hi+1 >= len(valid) or hi-lo >= 48:
                continue
            # Ignore a few unreliable flashes on either side of the gap.
            left = max(0, lo-min(16,hi-lo+3))
            right = min(len(valid)-1,hi+5)
            span = right-left+1
            if span > budget or not valid[right]:
                continue
            mm.throw_exception_if_processing_interrupted()
            budget -= span
            seed = unpack_masks(packed[right,i:i+1]).float()
            back = SAM3_VideoTrack.execute(images=part[left:right+1].flip(0),model=model,
                                           initial_mask=seed).result[0].get("packed_masks")
            if back is None or len(back) != span or back.shape[2:] != packed.shape[2:]:
                continue
            back = back.cpu()
            # A false reappearance (e.g. on another person) must not fill the gap.
            agree = any(_iou(_small_masks(back[right-k])[0],_small_masks(packed[k])[i]) >= .45
                        for k in range(lo-1,left-1,-1) if valid[k])
            others = [b if i == a else a for a,b in independent if i in (a,b)]
            if not agree and not _continuous_return(packed, back, i, others, lo, right):
                continue
            for t in range(lo, right):
                mask = _small_masks(back[right-t])[0]
                size = np.count_nonzero(mask)
                if not size:
                    continue
                current = _small_masks(packed[t])
                if valid[t] and np.count_nonzero(current[i]) >= .2 * size:
                    continue
                if any(np.count_nonzero(mask & current[j]) > .25 * size for j in others):
                    continue
                packed[t,i].copy_(back[right-t,0])


def track(shot,indices,model):
    from comfy_extras.nodes_sam3 import SAM3_VideoTrack
    from comfy.ldm.sam3.tracker import pack_masks
    keys = sorted(indices)
    if keys:
        for frame in keys:
            masks = indices[frame]
            # An explicit correction supersedes the previous track from this frame.
            pieces = {}
            for i,mask in masks.items():
                stop = next((k for k in keys if k>frame and i in indices[k]),len(shot))
                pieces.setdefault((frame,stop,1),[]).append(i)
                if frame>0 and not any(i in indices[k] for k in keys if k<frame):
                    pieces.setdefault((frame,-1,-1),[]).append(i)
            for (a,b,step),ids in pieces.items():
                init = torch.stack([masks[i] for i in ids]).float()
                if abs(b-a)==1:
                    if init.shape[-1]%8:
                        init=F.interpolate(init[:,None],(init.shape[-2],(init.shape[-1]+7)//8*8),mode="nearest")[:,0]
                    packed = pack_masks((init>0)[None])
                else:
                    part = shot[a:b] if step==1 else shot[:a+1].flip(0)
                    data = SAM3_VideoTrack.execute(images=part,model=model,initial_mask=init).result[0]
                    packed = data.get("packed_masks")
                    if packed is not None:
                        packed = packed.cpu()
                        # Never paste the first silhouette onto a moving subject.
                        keep_identities(packed)
                        recover_gaps(part,packed,model)
                if packed is not None:
                    yield a,step,ids,packed.cpu()


def tint(images,tracks,items,strength):
    from comfy.ldm.sam3.tracker import unpack_masks
    result = images.clone()
    h,w = images.shape[1:3]
    colors = [images.new_tensor(list(bytes.fromhex(it["color"][1:])))/255 for it in items]
    # Later layers win at overlaps. Use base luminance so changing one swatch never darkens another.
    for index,base in enumerate(colors):
        for start,step,ids,packed in tracks:
            if index not in ids:
                continue
            slot = ids.index(index)
            for k in range(0,len(packed),8):
                mm.throw_exception_if_processing_interrupted()
                alpha = unpack_masks(packed[k:k+8,slot]).unsqueeze(1).float()
                alpha = F.interpolate(alpha,(h,w),mode="bilinear",align_corners=False)
                alpha = F.avg_pool2d(alpha,3,stride=1,padding=1,count_include_pad=False).movedim(1,-1).to(images) * strength
                a = start+step*k
                sl = slice(a,a+len(alpha)) if step==1 else slice(a-len(alpha)+1,a+1)
                if step<0:
                    alpha = alpha.flip(0)
                rgb = images[sl,...,:3]
                light = rgb.mean(-1,keepdim=True)
                paint = (base*(light/.76).clamp(max=1.08)+(light-.81).clamp(min=0)*.86).clamp(0,1)
                result[sl,...,:3].lerp_(paint,alpha)
    return result


def preview_jpeg(frame):
    import base64
    from io import BytesIO
    rgb = frame[..., :3].detach().float().cpu().clamp(0,1).mul(255).byte().numpy()
    im = Image.fromarray(rgb)
    im.thumbnail((960,960), Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf,format="JPEG",quality=91,subsampling=0)
    return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")


# One compressed set of masks, independent of the existing full-video tracker cache.
# Neither user frames nor URLs are stored in the cache key.
_preview_cache = None


@torch.inference_mode()
def preview_palette(body):
    import base64
    import hashlib
    from io import BytesIO
    from server import PromptServer
    global _preview_cache
    image = body.get("frame")
    spec = body.get("palette")
    if not isinstance(image,str) or not image.startswith("data:image/jpeg;base64,") or len(image)>1_850_000:
        raise ValueError("没有收到有效的预览帧，请重新打开分色面板。")
    if not isinstance(spec,dict) or not isinstance(spec.get("items"),list):
        raise ValueError("请先选择分色对象。")
    raw = base64.b64decode(image.partition(",")[2],validate=True)
    with Image.open(BytesIO(raw),formats=["JPEG"]) as frame:
        if min(frame.size)<8 or max(frame.size)>1024:
            raise ValueError("预览图长边应在 1024 像素以内。")
        pixels = np.array(frame.convert("RGB"))
    for item in spec['items']:
        if not isinstance(item,dict) or item.get("mode") not in ("point","auto"):
            raise ValueError("请选择画面点选或按类别。")
        if item["mode"]=="point":
            anchors = item.get('anchors',[])
            if len(anchors)!=1 or anchors[0].get('frame')!=0 or len(anchors[0]['points'])>256:
                raise ValueError("单帧预览每个对象最多支持 256 个点。")
    items,strength = parse_rules(json.dumps(spec))
    if not items:
        raise ValueError("当前帧没有可预览的对象。")
    # Preview only the supplied still. Never open paths or request arbitrary URLs.
    frames = torch.from_numpy(pixels).float().div_(255)[None]
    shape = [{k:v for k,v in it.items() if k in ('mode','query','index','anchors')} for it in items]
    key = hashlib.sha256(raw+json.dumps(shape,sort_keys=True).encode()).digest()
    cache = _preview_cache
    if cache and cache[0]==key:
        _,tracks,found=cache
    else:
        if PromptServer.instance.prompt_queue.get_tasks_remaining():
            return {"busy":True}
        if not folder_paths.get_full_path("checkpoints",MODEL):
            raise ValueError("未找到 SAM 3.1 模型，当前仅显示定位图。")
        from nodes import CheckpointLoaderSimple
        model,clip,_ = CheckpointLoaderSimple().load_checkpoint(MODEL)
        if PromptServer.instance.prompt_queue.get_tasks_remaining():
            return {"busy":True}
        groups = seeds(frames,0,items,model,clip)
        tracks = list(track(frames,groups,model)) if groups else []
        found = sorted(groups.get(0,{}))
        _preview_cache = key,tracks,found
    # For a coloured reference keep the original luminance but show an unpainted neutral base.
    neutral = frames.mean(-1,keepdim=True).expand_as(frames).contiguous()
    result = tint(neutral,tracks,items,strength) if tracks else neutral
    return {"preview":preview_jpeg(result[0]),"found":found,"count":len(items)}


def palette_result(frames, spec, message):
    # A compact UI-only still from the exact post-tint tensor. Do not write it into workflow widgets.
    first = next((a["frame"] for it in spec.get("items",[]) if it.get("mode")=="point"
                  for a in it.get("anchors",[])),0)
    index = min(max(0,int(spec.get("previewFrame",first))),len(frames)-1)
    ui = {"palette_status":[message]}
    try:
        ui["palette_image"] = [{"preview":preview_jpeg(frames[index]),"frame":index}]
    except (OSError,ValueError,RuntimeError) as exc:
        print("[DapaoWhitePalette] 无法创建缩略图",type(exc).__name__)
    return {"ui":ui,"result":(frames,)}


class DapaoWhitePalette:
    DESCRIPTION = "应用后预览单帧，运行时自动校正分色跟踪。若有遮挡，节点会提示未跟住的帧。"
    CATEGORY = "🍭大炮工具箱/视频"
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("成片画面",)
    FUNCTION = "apply"
    INPUT_IS_LIST = True
    _cache = None

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"images":("IMAGE",{"display_name":"白模画面"}),
                            "palette":("STRING",{"default":"{}","dynamicPrompts":False})},
                "optional":{"lengths":("INT",{"forceInput":True,"display_name":"镜头帧数"})}}

    def apply(self,images,palette,lengths=None):
        frames = images[0]
        items,strength = parse_rules(palette[0])
        if not items or not strength:
            return {"ui":{"palette_status":["纯白模式 · 未加载分割模型"]},"result":(frames,)}
        lengths = lengths or [len(frames)]
        if sum(lengths)!=len(frames) or any(n<=0 for n in lengths):
            raise ValueError("分色收到的镜头帧数与视频长度不一致。请重新执行选段。")
        for it in items:
            if it.get("mode")!="auto" and any(not 0<=int(a["frame"])<len(frames) for a in it["anchors"]):
                raise ValueError("选段已改变，标记超出成片。请清除旧标记并在新画面点选。")
        key = (tuple(lengths),json.dumps([{k:v for k,v in it.items() if k not in ("label","color")} for it in items],sort_keys=True))
        cache = type(self)._cache
        if cache and cache[0]() is frames and cache[1]==key:
            tracks,missed = cache[2:]
        else:
            type(self)._cache = None
            from nodes import CheckpointLoaderSimple
            if not folder_paths.get_full_path("checkpoints",MODEL):
                raise ValueError(f"启用分色需要 checkpoints/{MODEL}，关闭分色仍可生成白模。")
            model,clip,_ = CheckpointLoaderSimple().load_checkpoint(MODEL)
            tracks,missed = [],[]
            start = 0
            for j,n in enumerate(lengths):
                shot = frames[start:start+n]
                groups = seeds(shot,start,items,model,clip)
                covered = np.zeros((len(items),n),dtype=bool)
                if groups:
                    for a,step,ids,packed in track(shot,groups,model):
                        tracks.append((start+a,step,ids,packed))
                        visible = packed.numpy().reshape(len(packed),len(ids),-1).any(-1)
                        frames_here = a + step*np.arange(len(packed))
                        covered[np.ix_(ids,frames_here)] |= visible.T
                if not covered.all():
                    lost = [(i, start+int(np.argmin(row))) for i,row in enumerate(covered) if not row.all()]
                    missed.append((j+1,lost))
                start += n
            if sum(p.numel() for _,_,_,p in tracks)<192*1024*1024:
                type(self)._cache = weakref.ref(frames),key,tracks,missed
        msg = f"已处理 {len(items)} 个元素 · {len(lengths)} 镜"
        if missed:
            j, lost = missed[0]
            i, frame = min(lost,key=lambda value:value[1])
            label = items[i].get("label") or f"元素 {i+1}"
            msg = f"镜头 {j} · 第 {frame+1} 帧未跟住「{label}」。若仍在画面内，可在该处补点。"
        result = tint(frames,tracks,items,strength) if tracks else frames
        return palette_result(result,json.loads(palette[0]),msg)


NODE_CLASS_MAPPINGS = {"DapaoWhiteSource":DapaoWhiteSource,"DapaoWhitePalette":DapaoWhitePalette}
NODE_DISPLAY_NAME_MAPPINGS = {"DapaoWhiteSource":"大炮白模 · 素材与模式","DapaoWhitePalette":"大炮白模 · 元素分色"}
