"""Optional H3 controls. All inference goes through installed ComfyUI/Tela nodes."""
import logging
import math
import secrets
from pathlib import Path

LOG = logging.getLogger(__name__)
CATEGORY = "大炮工具箱/Tela H3"
MAX_SEED = (1 << 53) - 1
PRESETS = {
    "人物替换": (("h3_character_swap_pro4500_1000.safetensors", 1.),),
    "电影镜头": (("Minimax H3真实电影质感V0.1（解决张量报错）.safetensors", 1.),),
    "破限风格": (("MysticXXX_MMH3-V4-ref2va.safetensors", 1.),),
    "打斗动作": (("H3_Combat_V2.safetensors", .65), ("Motion_Repair_V2.safetensors", .4),
              ("H3_Fight_Flow_V1.safetensors", .35), ("H3_speed_slider_1.1.safetensors", 4.)),
}
UPSCALER = "minimax_h3_latent_upscaler_3d_fp16.safetensors"
DECODE_VAE = r"Minimax-h3\minimax_h3_video_vae_fp16.safetensors"
DEFAULT_SCRIPT = "5 | 镜头平稳跟随主体向前运动，延续上一段的环境和声音。\n5 | 主体减速停下，镜头缓慢拉远，环境声自然延续。"


def toggle(tip):
    return ("BOOLEAN", {"default":False, "label_on":"开启", "label_off":"关闭", "tooltip":tip})


class DapaoH3StudioControls:
    CATEGORY = CATEGORY
    FUNCTION = "configure"
    RETURN_TYPES = ("DAPAO_H3_CONTROLS",)
    RETURN_NAMES = ("创作设置",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "随机种子":toggle("关闭时按下方种子生成。开启时每次运行重选一个，实际值在运行信息显示。"),
            "固定种子":("INT",{"min":0,"max":MAX_SEED,"default":31415926,"step":1,"control_after_generate":False}),
            "电影镜头":toggle("旧版真实电影质感，强度 1。"),
            "打斗动作":toggle("沿用原版四个动作 LoRA，依次为 0.65、0.4、0.35、4。"),
            "人物替换":toggle("多模态参考下指定人物图和普通视频。加载原版角色替换 LoRA，仍需在提示词里写明替换关系。"),
            "破限风格":toggle("旧版独立风格预设，强度 1。请勿在手动 LoRA 里重复添加。"),
        }}

    @classmethod
    def IS_CHANGED(cls, 随机种子=False, **_):
        return float("nan") if 随机种子 else False

    def configure(self, 随机种子, 固定种子, **kw):
        seed=secrets.randbelow(MAX_SEED+1) if 随机种子 else int(固定种子)
        return (dict(seed=seed, random=随机种子, presets=tuple(k for k in PRESETS if kw.get(k))),)


class DapaoH3ExternalSeedPresets:
    """Accept one resolved integer from the native seed node, shared by both engines."""
    CATEGORY = CATEGORY
    FUNCTION = "configure"
    RETURN_TYPES = ("DAPAO_H3_CONTROLS",)
    RETURN_NAMES = ("创作设置",)

    @classmethod
    def INPUT_TYPES(cls):
        options = DapaoH3StudioControls.INPUT_TYPES()["required"]
        return {"required": {
            "固定种子": ("INT", {"forceInput": True, "min": 0, "max": MAX_SEED,
                                  "tooltip": "连接上方的随机种子节点。此处将本次值原样传给两个引擎。"}),
            **{k: v for k, v in options.items() if k in PRESETS},
        }}

    def configure(self, 固定种子, **kw):
        seed = int(固定种子)
        if not 0 <= seed <= MAX_SEED:
            raise ValueError("请连接种子节点，使用它提供的本次种子。")
        return (dict(seed=seed, random=None, presets=tuple(k for k in PRESETS if kw.get(k))),)


def segment_plan(seconds, script):
    base = round(seconds*24)
    target = base
    actual = 5+17*math.ceil((max(5,base)-5)/17)
    segments=[]
    if not (2 <= seconds <= 15):
        raise ValueError("启用分段续写时，首段时长请设为 2 到 15 秒。")
    for lineno, raw in enumerate(script.splitlines(),1):
        if not raw.strip():
            continue
        sec,_,prompt=raw.replace("｜","|",1).partition("|")
        try:
            duration=float(sec.strip().removesuffix("秒"))
        except ValueError:
            duration=0
        if not 2 <= duration <= 15 or not prompt.strip():
            raise ValueError(f"续段脚本第 {lineno} 行格式应为「5 | 下一段的动作、镜头和声音」，每段 2 到 15 秒。")
        target+=round(duration*24)
        steps=max(1,math.ceil((target-actual)/17))
        segments.append((22+steps*17,prompt.strip()))
        actual+=steps*17
    if not 1 <= len(segments) <= 5:
        raise ValueError("分段续写需要 1 到 5 行续段脚本。首段用 03 区的创作要求。")
    return target, segments


class DapaoH3PassPlan:
    CATEGORY = CATEGORY
    FUNCTION = "plan"
    RETURN_TYPES = ("DAPAO_H3_PLAN","INT","INT","STRING")
    RETURN_NAMES = ("执行设置","视频种子","总帧数","运行信息")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "创作设置":("DAPAO_H3_CONTROLS",),"任务":("DAPAO_TELA_H3_SETTINGS",),
            "首段秒数":("FLOAT",{"forceInput":True}),"宽":("INT",{"forceInput":True}),"高":("INT",{"forceInput":True}),
            "二阶放大":toggle("仅 Tela。在生成中放大音画潜变量并做三步低降噪精修。后期成片放大另有独立开关。"),
            "精修倍率":(["1.25x","1.5x","2x"],{"default":"1.5x","tooltip":"每边按 32 像素对齐。成片再放大会继续乘上后期倍率。"}),
            "分段续写":toggle("仅 Tela。保留首段末尾 22 帧供续段采样，再去掉重叠音画。首段时长和每行秒数相加。"),
            "续段脚本":("STRING",{"default":DEFAULT_SCRIPT,"multiline":True,"dynamicPrompts":False,"tooltip":"每行写 秒数 | 本段完整提示词。每段 2–15 秒，最多 5 行。仅首段使用提示词优化。"}),
        }}

    def plan(self, 创作设置, 任务, 首段秒数, 宽, 高, 二阶放大, 精修倍率, 分段续写, 续段脚本):
        if 任务["classic"] and (二阶放大 or 分段续写):
            raise ValueError("二阶放大及分段续写需要在 01 区选择「Tela 极速」。原版 H3 可用成片放大。")
        if 分段续写 and 任务["sound"] in (2,3):
            raise ValueError("分段续写会生成新的声音，请切回自动声音，或关闭分段续写以保留固定音轨。")
        groups=创作设置["presets"]
        if "人物替换" in groups and not (任务["multi"] and not 任务["white"] and 任务["ni"] and 任务["nv"]):
            raise ValueError("请选多模态参考，开启人物图和普通视频，或关闭「人物替换」。")
        seconds=float(首段秒数)
        if not 0 < seconds <= 15:
            raise ValueError("首段时长请设为大于 0 且不超过 15 秒。")
        frames, segments = segment_plan(seconds,续段脚本) if 分段续写 else (max(1,round(seconds*24)), [])
        factor=float(精修倍率[:-1]) if 二阶放大 else 1.
        w2,h2=(int(math.floor(i*factor/32+.5))*32 for i in (宽,高))
        if 二阶放大 and (w2<=宽 or h2<=高):
            raise ValueError("当前宽高过小，无法按 32 像素对齐精修，请提高倍率或基础尺寸。")
        plan=dict(创作设置,width=宽,height=高,refine=二阶放大,out_w=w2,out_h=h2,segments=segments)
        seed_label='本次' if plan['random'] is None else ('随机' if plan['random'] else '固定')
        summary=(f"{seed_label}种子   {plan['seed']}\n"
                 f"{len(segments)+1} 段   ·   {frames/24:g} 秒   ·   {frames} 帧\n"
                 f"首采   {宽} × {高}   " + (f"→   二阶   {w2} × {h2}" if 二阶放大 else "·   不做二阶精修")+
                 "\n预设   "+("、".join(groups) or "关闭"))
        LOG.info("[H3 运行] %s", summary.replace("\n"," | "))
        return plan, plan["seed"], frames, summary


class DapaoH3PresetLoader:
    """Two instances use the same ordered presets without loading the other engine."""
    CATEGORY = CATEGORY
    FUNCTION = "apply"
    RETURN_TYPES = ("MIE_TELA_LORA_STACK","MODEL")
    RETURN_NAMES = ("Tela LoRA","原版模型")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"设置":("DAPAO_H3_PLAN",)},
                "optional":{"stack":("MIE_TELA_LORA_STACK",),"model":("MODEL",)}}

    def apply(self, 设置, stack=None, model=None):
        if not 设置["presets"]:
            return stack,model
        import nodes,folder_paths
        if (stack is None)==(model is None):
            raise ValueError("每个 LoRA 预设加载器只接一种引擎。")
        rows=[row for k in 设置["presets"] for row in PRESETS[k]]
        existing={Path(str(getattr(item,"path",""))).name.casefold() for item in stack or ()}
        for name,strength in rows:
            if name.casefold() in existing:
                raise ValueError(f"手动 LoRA 和预设重复，请移除其中一处的 {name}。")
            if not folder_paths.get_full_path("loras",name):
                raise ValueError(f"缺少预设 LoRA {name}。请补齐文件或关闭该预设。")
        for name,strength in rows:
            if model is None:
                stack=nodes.NODE_CLASS_MAPPINGS["MieTelaAddLoRA"].execute(
                    lora=name,strength=strength,apply_mode="auto",stack=stack).args[0]
            else:
                model=nodes.LoraLoaderModelOnly().load_lora_model_only(model,name,strength)[0]
            LOG.info("[H3 预设] %s %s %g","Tela" if model is None else "原版",name,strength)
        return stack,model


class DapaoTelaPasses:
    """Use the stock Segment Sampler for each continuation and each optional second pass."""
    CATEGORY = CATEGORY
    FUNCTION = "finish"
    RETURN_TYPES = ("IMAGE","AUDIO")
    RETURN_NAMES = ("画面","声音")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "设置":("DAPAO_H3_PLAN",),"画面":("IMAGE",),"声音":("AUDIO",),
            "首段提示词":("STRING",{"forceInput":True}),
            "首段潜变量":("LATENT",{"rawLink":True}),"模型":("MIE_TELA_MODEL",{"rawLink":True}),
            "参数":("MIE_TELA_OPTIONS",{"rawLink":True}),"采样曲线":("SIGMAS",{"rawLink":True}),
        },"hidden":{"parent":"UNIQUE_ID","dynprompt":"DYNPROMPT"}}

    def finish(self,设置,画面,声音,首段提示词,首段潜变量,模型,参数,采样曲线,parent,dynprompt):
        p=设置
        if not (p["refine"] or p["segments"]):
            return 画面,声音
        from comfy_execution.graph_utils import GraphBuilder
        graph=GraphBuilder()
        raw=dynprompt.get_node(parent)["inputs"]
        images,track=raw["画面"],raw["声音"]
        av,pcm=首段潜变量,track
        vae=graph.node("VAELoader",vae_name=DECODE_VAE).out(0)
        if p["refine"]:
            up=graph.node("LatentUpscaleModelLoader",model_name=UPSCALER).out(0)
        refined_history=None
        for i,(length,text) in enumerate([(len(画面),首段提示词),*p["segments"]]):
            seed=(p["seed"]+i)%(MAX_SEED+1)
            shared=dict(model=模型,mode="FL2VA",options=参数,seed=seed,prompt=text,
                        sampler="euler",scheduler="default",video_shift=12.,audio_shift=3.,drift_control="off")
            if i:
                empty=graph.node("EmptyMiniMaxH3LatentAV",width=p["width"],height=p["height"],length=length)
                shot=graph.node("MieTelaSegmentSamplerV1",**shared,samples=empty.out(0),
                      start_from="empty latent",steps=6,denoise=1.,previous=av,history_frames=22,
                      continuation_mode="audio_video",sigmas=采样曲线)
                video,pcm,av=shot.out(0),shot.out(1),shot.out(2)
            if p["refine"]:
                scaled=graph.node("MiniMaxH3LatentUpscaleWithModel",samples=av,model=up,
                                  width=p["out_w"],height=p["out_h"])
                history=dict(previous=refined_history,history_frames=22,continuation_mode="audio_video") if i else {}
                second=graph.node("MieTelaSegmentSamplerV1",**shared,samples=scaled.out(0),
                        start_from="input latent",steps=3,denoise=.2,original_audio=pcm,**history)
                video,refined_history=second.out(0),second.out(2)
            if i or p["refine"]:
                decoded=graph.node("VAEDecode",samples=video,vae=vae).out(0)
                if i:
                    join=graph.node("MieTelaJoinH3Segments",images_a=images,audio_a=track,
                                    images_b=decoded,audio_b=pcm,overlap_frames=22)
                    images,track=join.out(0),join.out(1)
                else:
                    images=decoded
            LOG.info("[H3 分段] %s | %d frames | seed=%d | second=%s",i+1,length,seed,p["refine"])
        return {"result":(images,track),"expand":graph.finalize()}


NODE_CLASS_MAPPINGS = {c.__name__:c for c in (DapaoH3StudioControls,DapaoH3ExternalSeedPresets,DapaoH3PassPlan,DapaoH3PresetLoader,DapaoTelaPasses)}
NODE_DISPLAY_NAME_MAPPINGS = {
    "DapaoH3ExternalSeedPresets":"H3 · 常用 LoRA 与节点导航",
    "DapaoH3StudioControls":"H3 · 种子和常用 LoRA",
    "DapaoH3PassPlan":"H3 · 续写与二阶放大设置",
    "DapaoH3PresetLoader":"H3 · 预设 LoRA 加载",
    "DapaoTelaPasses":"Tela · 音画续写与二阶精修",
}
