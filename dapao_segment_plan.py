import math
import numpy as np

SMART = "智能分段（按画面）"
TIMED = "按时长分段"


DIRECT = "不分段（整段直出）"
MANUAL = "手动指定切点"


def explicit_windows(total, mode, cut_text):
    if mode == DIRECT:
        if total > 360:
            raise ValueError("当前 H3 工作流单次上限为 15 秒。请缩短选区，或改选手动、按时长或智能分段。")
        return [(0, total)]
    tokens = cut_text.replace("，", ",").strip().split(",")
    cuts = []
    for token in tokens:
        try:
            frame = round(float(token) * 24)
        except (ValueError, OverflowError):
            raise ValueError("手动切点请填写相对选区起点的秒数，例如 5,10。") from None
        if frame <= (cuts[-1] if cuts else 0) or frame >= total:
            raise ValueError("手动切点必须递增，且在选区起点与终点之间。")
        cuts.append(frame)
    bounds = [0, *cuts, total]
    parts = [(a if a == 0 else a-12, b) for a,b in zip(bounds, bounds[1:])]
    if cuts[0] < 12:
        raise ValueError("第一个切点至少为 0.5 秒，以保留拼接需要的 12 帧。")
    if any(b-a > 360 for a,b in parts):
        raise ValueError("每段含拼接所需的 0.5 秒重叠最多 15 秒。请补充切点。")
    return parts


def windows(images, single_seconds, mode, cut_text=""): 
    total = len(images)
    if mode in (DIRECT, MANUAL):
        return explicit_windows(total, mode, cut_text)
    if mode == TIMED:
        limit = round(single_seconds * 24)
        count = 1 if total <= limit else math.ceil(total / min(132, limit))
        return [(max(0, total*i//count-6), min(total, total*(i+1)//count+6)) for i in range(count)]
    if total <= 360:
        return [(0, total)]

    # Subsample in space only. A change that disappears two frames later is often a flash.
    h, w = images.shape[1:3]
    thumb = images[:, ::max(1, h//32), ::max(1, w//48), :3].detach().float().cpu().numpy()
    motion = np.zeros(total)
    motion[1:] = np.abs(np.diff(thumb, axis=0)).mean(axis=(1, 2, 3))
    cuts = []
    for i in range(24, total-23):
        baseline = np.median(motion[i-12:i+13])
        if motion[i] < max(0.085, baseline*3.5) or motion[i] < max(motion[i-2:i+3]):
            continue
        persistent = np.abs(thumb[i+2] - thumb[i-2]).mean()
        if persistent >= 0.65 * motion[i]:
            if cuts and i-cuts[-1] < 24:
                if motion[i] > motion[cuts[-1]]:
                    cuts[-1] = i
            else:
                cuts.append(i)

    boundaries = [0]
    for end in cuts + [total]:
        start = boundaries[-1]
        while end-start > (360 if start == 0 else 348):
            pieces = math.ceil((end-start)/348)
            target = start + (end-start)//pieces
            lo = max(start+24, target-24)
            hi = min(end-24, start+348, target+24)
            # Prefer a quiet transition near the balanced split rather than a moving hand.
            split = min(range(lo, hi+1), key=lambda j: motion[j-2:j+3].mean()+abs(j-target)*0.00015)
            boundaries.append(split)
            start = split
        boundaries.append(end)
    # The join keeps the earlier segment through its last frame and skips the next 12 duplicate frames.
    return [(max(0, a-12), b) for a,b in zip(boundaries, boundaries[1:])]


class DapaoSegmentWindow:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "get"
    RETURN_TYPES = ("INT","INT")
    RETURN_NAMES = ("开始帧","结束帧")
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"plan":("DAPAO_SEGMENT_PLAN",),"index":("INT",{"forceInput":True})}}
    def get(self, plan, index):
        return plan[index]

SEMANTIC = "智能分段（大炮LLM＋画面）"

class DapaoShotOverview:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "make"
    RETURN_TYPES = ("IMAGE",)
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"images":("IMAGE",)}}
    def make(self, images):
        from PIL import Image, ImageDraw, ImageOps
        import torch
        count = min(36, max(2, math.ceil(len(images)/18)))
        cols = min(6, count)
        sheet = Image.new("RGB", (cols*192, math.ceil(count/cols)*180))
        draw = ImageDraw.Draw(sheet)
        for j, i in enumerate(np.linspace(0,len(images)-1,count).round().astype(int)):
            im = Image.fromarray((images[i].detach().cpu().numpy().clip(0,1)*255).astype("uint8"))
            im = ImageOps.contain(im,(192,156))
            x,y=(j%cols)*192,(j//cols)*180
            sheet.paste(im,(x+(192-im.width)//2,y))
            draw.text((x+5,y+157),f"{i/24:.2f} s",fill="white")
        return (torch.from_numpy(np.asarray(sheet).copy()).float().div_(255).unsqueeze(0),)


class DapaoReviewedPlan:
    CATEGORY = "🍭大炮工具箱/视频"
    FUNCTION = "resolve"
    RETURN_TYPES = ("DAPAO_SEGMENT_PLAN","INT","STRING")
    RETURN_NAMES = ("执行计划","段数","实际切点记录")
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"plan":("DAPAO_SEGMENT_PLAN",),"review":("STRING",{"forceInput":True,"lazy":True})}}
    def check_lazy_status(self,plan,review=None):
        return ["review"] if plan["mode"]==SEMANTIC and len(plan["windows"])>1 and review is None else []
    def resolve(self,plan,review=None):
        import json,re
        parts=plan["windows"]
        accepted=[]
        state={DIRECT: "整段直出", MANUAL: "手动切点", TIMED: "按时长"}.get(plan["mode"], "画面检测")
        if plan["mode"]==SEMANTIC and len(parts)>1:
            m=re.search(r'\{[^{}]*\}',review or "")
            try:
                cuts=json.loads(m.group())["cuts"]
                if not isinstance(cuts,list):raise ValueError()
                proposed=sorted({round(t*24) for t in cuts if type(t) in (int,float) and math.isfinite(t) and 0<t<parts[-1][1]/24})
                state="LLM已分析"
            except (ValueError,KeyError,AttributeError):
                proposed=[];state="LLM输出无效，使用画面检测"
            # Align suggestions to an actual transition within half a second.
            signal=plan["motion"];end=parts[-1][1]
            boundaries=[0]+[b for a,b in parts]
            for p in proposed:
                nearby=min(boundaries,key=lambda b:abs(b-p))
                if abs(nearby-p)<=18:
                    if 0<nearby<end:accepted.append(nearby)
                    continue
                candidates=range(max(24,p-12),min(end-24,p+12)+1)
                if not candidates:continue
                strongest=max(candidates,key=lambda i:signal[i])
                pos=strongest if signal[strongest]>.08 else min(candidates,key=lambda i:signal[i]+abs(i-p)*.0003)
                if min(abs(b-pos) for b in boundaries)>=36:
                    boundaries.append(pos);accepted.append(pos)
            boundaries.sort()
            parts=[(max(0,a-12),b) for a,b in zip(boundaries,boundaries[1:])]
        offset=plan.get("offset",0.0)
        # Time-mode windows include six frames on both sides of each nominal boundary.
        cuts=[b-(6 if plan["mode"]==TIMED else 0) for _,b in parts[:-1]]
        report=json.dumps({"route":state,"选区切点秒":[round(x/24,3) for x in cuts],"原片切点秒":[round(offset+x/24,3) for x in cuts],"llm_frames":sorted(set(accepted)),"windows":parts},ensure_ascii=False)
        return parts,len(parts),report
