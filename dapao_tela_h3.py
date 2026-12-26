"""Shared controls and lazy media inputs for the two H3 sampling paths."""
from fractions import Fraction
import logging
import torch
from comfy_api.latest import InputImpl, Types

ENGINES = ["Tela 极速", "原版 H3"]
MODES = ["首帧图生视频", "文生视频", "首尾帧动画", "尾帧引导", "多模态参考", "白模预演", "自动 · 按素材数量"]
SOUNDS = ["关闭 · 生成新声音", "参考音色", "固定音轨 1", "保留视频 1 原声", "自动 · 按音频开关"]
LOCKS = ["不锁帧", "锁首帧", "锁尾帧", "锁首尾帧"]
CFG = "DAPAO_TELA_H3_SETTINGS"
BUNDLE = "DAPAO_TELA_H3_BUNDLE"
CATEGORY = "大炮工具箱/Tela H3"
LOG = logging.getLogger(__name__)


class DapaoTelaSlotSwitches:
    """One source of truth for reference selection. Slot numbers are one-based."""
    CATEGORY = CATEGORY
    FUNCTION = "select"
    RETURN_TYPES = ("INT", "INT", "INT", "DAPAO_TELA_SLOTS")
    RETURN_NAMES = ("参考图数量", "视频数量", "音色数量", "已选槽位")
    GROUPS = (("图", 6), ("视频", 3), ("音频", 3))

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            f"{kind}{i}": ("BOOLEAN", {"default": kind == "图" and i == 1,
              "label_on": "开启", "label_off": "关闭",
              "tooltip": "多模态或白模可跳号选择，分别按开启顺序从 1 重新编号。固定首帧仍使用主图。"})
            for kind, count in cls.GROUPS for i in range(1, count+1)}}

    def select(self, **kw):
        groups = tuple(tuple(i for i in range(1, count+1) if kw.get(f"{kind}{i}"))
                       for kind, count in self.GROUPS)
        # Legacy control has a minimum of one for 音色数量. The actual set can be empty.
        return len(groups[0]), len(groups[1]), max(1, len(groups[2])), groups


def _plan(运行方式, 生成模式, 优化提示词, 参考图数量, 视频数量, 声音方式, 音色数量, 参考锁帧, 已选槽位=None, **_):
    mode = MODES.index(生成模式)
    sound = SOUNDS.index(声音方式)
    locks = LOCKS.index(参考锁帧)
    if 已选槽位 is None:
        pics, videos, audio = (tuple(range(1, n+1)) for n in (参考图数量, 视频数量, 音色数量))
        if sound == 4:
            sound = 0
    else:
        pics, videos, audio = 已选槽位
    ni, nv = len(pics), len(videos)
    if sound == 4:
        sound = int(bool(audio) and mode in (4, 5, 6))
    classic = 运行方式 == ENGINES[1]
    if mode == 6:
        mode = 4 if nv or ni > 1 or sound in (1, 3) or locks or (ni and pics[0]!=1) else (1 if ni == 0 else 0)
    multi = mode in (4, 5)
    if sound in (1, 3) and not multi:
        raise ValueError("音色参考请用多模态或白模，视频原声请用多模态。首尾帧或文生视频可用固定音轨 1。")
    if sound == 1 and not audio:
        raise ValueError("参考音色需要在左侧打开至少一个音频开关，或将声音方式改为自动。")
    if mode == 4 and not (ni or nv or locks):
        raise ValueError("多模态参考需要图片、视频或锁帧。纯文字请选文生视频。")
    if mode == 5 and nv > 2:
        raise ValueError("白模占一路，最多再开启 2 段普通视频。")
    if mode == 5 and sound == 3:
        raise ValueError("白模仅参考动作和镜头。请关闭视频原声或选择固定音轨 1。")
    if sound == 3 and not nv:
        raise ValueError("使用视频原声需要启用至少一段视频。")
    if not multi:
        pics, videos = ((1,) if mode in (0, 2) else ()), ()
    audio = audio if sound == 1 else ((1,) if sound == 2 else ())
    return dict(mode=mode, classic=classic, multi=multi, white=mode==5, opt=优化提示词,
                first=mode in (0,2), last=mode in (2,3),
                ni=len(pics), nv=len(videos), sound=sound, na=len(audio), locks=locks if multi else 0,
                pic_ids=pics, video_ids=videos, audio_ids=audio)


class DapaoTelaControl:
    CATEGORY = CATEGORY
    FUNCTION = "plan"
    RETURN_TYPES = (CFG, "IMAGE")
    RETURN_NAMES = ("任务", "尺寸参考")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "运行方式":(ENGINES, {"default":ENGINES[0],"tooltip":"Tela 用 Spark 六步。原版使用旧全能 H3 的 INT8 和 SelfLift，白模时另走单采衰减。只运行选中一路。"}),
            "生成模式":(MODES, {"default":MODES[0], "tooltip":"首帧固定开场。多模态用图片、视频和音色参考。白模从第 07 区读取无声预演。"}),
            "优化提示词":("BOOLEAN", {"default":False,"label_on":"通用优化","label_off":"原文直出","tooltip":"两种引擎共用。按原意整理场景、动作、镜头、对白和声音。关闭时保留输入原文。"}),
            "参考图数量":("INT", {"min":0,"max":6,"default":1,"tooltip":"多模态和白模从主图 1 开始取图。自动模式中 0 图为文生、1 图为首帧，多图或有视频转多模态。"}),
            "视频数量":("INT", {"min":0,"max":3,"default":0,"tooltip":"第 06 区从视频 1 依次读取。白模本身不计入此处，白模模式额外视频最多 2 段。"}),
            "声音方式":(SOUNDS, {"default":SOUNDS[0],"tooltip":"自动时，多模态与白模用左侧勾选的音色，未选则生成新声音。固定音轨始终读取音频 1，视频原声取首个启用的普通视频。"}),
            "音色数量":("INT", {"min":1,"max":3,"default":1,"tooltip":"仅在参考音色时按数量读取。固定音轨只读音频 1。"}),
            "参考锁帧":(LOCKS, {"default":LOCKS[0],"tooltip":"多模态和白模可用第 07 区的锁首图、尾图控制起止画面，不占普通图片名额。"}),
        },"optional":{"主图":("IMAGE",{"lazy":True}),"尾图":("IMAGE",{"lazy":True}),
            "已选槽位":("DAPAO_TELA_SLOTS",),
            **{f"图{i}":("IMAGE",{"lazy":True}) for i in range(2,7)}}}

    @staticmethod
    def anchor_name(c):
        if c["pic_ids"]:
            i=c["pic_ids"][0]
            return "主图" if i==1 else f"图{i}"
        return "尾图" if c["last"] else None

    def check_lazy_status(self, **kw):
        name=self.anchor_name(_plan(**kw))
        return [name] if name else []

    def plan(self, **kw):
        c=_plan(**kw)
        anchor=kw.get(self.anchor_name(c))
        LOG.info("[H3 选择] 图=%s 视频=%s 音频=%s",c["pic_ids"],c["video_ids"],c["audio_ids"])
        return c,anchor


def _clip(video, seconds, number, keep_sound, limit=960):
    sub=video.as_trimmed(0, seconds, strict_duration=False)
    parts=(sub if sub is not None else video).get_components()
    frames,rate=parts.images,float(parts.frame_rate)
    if rate<=0 or len(frames)<1:
        raise ValueError(f"视频 {number} 没有可用画面或帧率。")
    count=min(round(len(frames)*24/rate),round(seconds*24))
    if count<5:
        raise ValueError(f"视频 {number} 太短，转换到 24 fps 后需要至少 5 帧。")
    if rate!=24:
        ids=(torch.arange(count,device=frames.device)*rate/24).floor().long().clamp_max(len(frames)-1)
        frames=frames.index_select(0,ids)
    frames=frames[:count,:,:,:3].contiguous()
    if max(frames.shape[1:3])>limit:
        # Bound cached guide memory without changing the native generation resolution.
        dims=[max(2,round(d*limit/max(frames.shape[1:3])/2)*2) for d in frames.shape[1:3]]
        frames=torch.nn.functional.interpolate(frames.movedim(-1,1),size=dims,mode="area").movedim(1,-1).contiguous()
    silent=InputImpl.VideoFromComponents(Types.VideoComponents(images=frames, frame_rate=Fraction(24,1)))
    if keep_sound and parts.audio is None:
        raise ValueError("视频 1 没有内嵌音轨。请改选固定音轨或生成新声音。")
    return frames,silent,parts.audio


def _brief(c, text):
    """Only the optimizer receives the media roles. Direct prompts bypass this function."""
    roles=[
        "图 1 是指定首帧，用它开场。",
        "纯文字创作，不引入不存在的素材编号。",
        "图 1 是首帧，图 2 是尾帧。安排两者之间连贯的动作变化。",
        "图 1 只决定最后一帧，前面的动作自然过渡到它。",
        "使用 Ref2VA 多模态参考。保留用户指定的素材用途，参考图不自动充当开场。",
        "使用 Ref2VA 白模预演。<Video 1> 只引导走位、时序、镜头轨迹和切点。人物与环境外观来自文字及参考图，忽略预演体块、标记和材质。额外普通视频从 <Video 2> 编号。",
    ]
    notes=[roles[c["mode"]]]
    if c["multi"]:
        notes.append(f"共有 {c['ni']} 张参考图和 {c['nv']+int(c['white'])} 段视频。")
        if c["locks"]: notes.append("另有独立起止帧约束："+LOCKS[c["locks"]]+'。')
    if c["sound"]==1:
        notes.append(f"有 {c['na']} 段音色参考，按用户指定的声音编号分配，不捏造音频内容。")
    elif c["sound"] in (2,3):
        notes.append("已有固定音轨，画面随声音推进，保留原有对白。")
    return "素材使用方式："+"".join(notes)+"\n按原意保留主体、题材、风格、对白和动作顺序。\n创作要求："+text


class DapaoTelaInputs:
    CATEGORY=CATEGORY
    FUNCTION="prepare"
    RETURN_TYPES=(("IMAGE",)*9+("AUDIO",)*3+
                  ("STRING","BOOLEAN","BOOLEAN","IMAGE","IMAGE","AUDIO",BUNDLE,"BOOLEAN","BOOLEAN")+
                  ("IMAGE",)*6+("BOOLEAN","COMBO"))
    RETURN_NAMES=(tuple(f"优化图{i}" for i in range(1,7))+tuple(f"视频{i}" for i in range(1,4))+
                  tuple(f"音频{i}" for i in range(1,4))+
                  ("优化输入","优化","多模态","首帧","尾帧","固定音轨","参考素材","白模","用原版")+
                  tuple(f"原版参考图{i}" for i in range(1,7))+("锁音轨","音频模式"))

    @classmethod
    def INPUT_TYPES(cls):
        inputs={key:(kind,{"lazy":True}) for kind,keys in [
            ("IMAGE",[f"图{i}" for i in range(1,7)]+["锁首图","尾图"]),
            ("VIDEO",[f"视频{i}" for i in range(1,4)]+["白模"]),
            ("AUDIO",[f"声音{i}" for i in range(1,4)])] for key in keys}
        return {"required":{"任务":(CFG,),"创作要求":("STRING",{"forceInput":True})},"optional":inputs}

    def check_lazy_status(self,任务,**kwargs):
        c=任务
        names=[f"{key}{i}" for key,ids in (("图",c["pic_ids"]),("视频",c["video_ids"]),("声音",c["audio_ids"])) for i in ids]
        if c["locks"] in (1,3): names.append("锁首图")
        if c["last"] or c["locks"] in (2,3): names.append("尾图")
        if c["white"]: names.append("白模")
        return names

    def prepare(self,任务,创作要求,**kw):
        c=任务
        def get(k):
            if kw.get(k) is None: raise ValueError(f"尚未加载{k}，请检查对应上传节点和启用数量。")
            return kw[k]
        pics=[get(f"图{i}")[:1] for i in c["pic_ids"]]
        first=pics[0] if c["first"] else None
        last=get("尾图")[:1] if c["last"] or c["locks"] in (2,3) else None
        pin=get("锁首图")[:1] if c["locks"] in (1,3) else None
        visual=pics if c["multi"] else [x for x in (first,last) if x is not None]
        total=c["nv"]+int(c["white"])
        vids=[]
        if c["white"]:
            vids.append(_clip(get("白模"),15/total,"白模",False,512))
        for order,i in enumerate(c["video_ids"]):
            vids.append(_clip(get(f"视频{i}"),15/total,i,c["sound"]==3 and order==0))
        sounds=[get(f"声音{i}") for i in c["audio_ids"]]
        if c["sound"]==1:
            sounds=[dict(a,waveform=a["waveform"][...,:round(15*a["sample_rate"]/len(sounds))].contiguous()) for a in sounds]
        fixed=sounds[0] if c["sound"]==2 else (vids[0][2] if c["sound"]==3 else None)
        refs=sounds if c["sound"]==1 else []
        images=pics if c["multi"] else []
        LOG.info("[H3 全能] %s | mode=%s pictures=%d video_frames=%s voices=%d fixed=%s optimize=%s whitebox=%s",
                 ENGINES[int(c["classic"])],MODES[c["mode"]],len(pics),[len(v[0]) for v in vids],len(refs),
                 fixed is not None,c["opt"],c["white"])
        pack=dict(pics=images,videos=[v[1] for v in vids],voices=refs,fixed=fixed,pin=pin,last=last)
        def fill(seq,n):return tuple(seq[:n])+(None,)*max(0,n-len(seq))
        return (*fill(visual,6),*fill([v[0] for v in vids],3),*fill(refs,3),
                _brief(c,创作要求) if c["opt"] else 创作要求,c["opt"],c["multi"],
                first if c["first"] else pin,last,fixed,pack,c["white"],c["classic"],
                *fill(images,6),fixed is not None,"lock_source" if fixed is not None else "native")


class DapaoTelaReferences:
    CATEGORY=CATEGORY
    FUNCTION="pack"
    RETURN_TYPES=("MIE_TELA_REF2VA_REFERENCES",)
    RETURN_NAMES=("多模态参考",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"素材":(BUNDLE,)}}

    def pack(self,素材):
        b=素材
        images=b["pics"]
        clips=b["voices"]
        guides=b["videos"]
        if len(images)+len(guides)+len(clips)>12:
            raise ValueError("多模态最多使用 6 张参考图、3 段视频和 3 段音频。")
        opts=dict(reference_images={f"image_{i}":x for i,x in enumerate(images)},include_guide_audio=False)
        if guides: opts["reference_video"]=guides[0] if len(guides)==1 else tuple(guides)
        if clips:
            opts["reference_audio"]=clips[0]
            opts["additional_reference_audio"]={f"audio_{i}":x for i,x in enumerate(clips[1:])}
        if b["fixed"] is not None: opts["source_audio"]=b["fixed"]
        if b["pin"] is not None or b["last"] is not None: opts["frame_locks"]=(b["pin"],b["last"])
        LOG.info("[H3 全能] Ref2VA | images=%d guides=%d voices=%d locks=%s/%s",len(images),len(guides),len(clips),b["pin"] is not None,b["last"] is not None)
        return (opts,)
