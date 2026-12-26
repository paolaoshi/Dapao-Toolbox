"""Prepare ordered Ref2VA references without loading the four-view branch by default."""
import torch.nn.functional as F

MODES = ["单图直用", "自动生成四视图", "已有四视图 · 2×2", "已有四视图 · 横排四栏"]



VIDEO_USES=("智能判断","借风格与节奏","仅借光色","仅借运镜","原片直接参考")
def video_policy(brief,selection,graph=None):
    import re
    text=brief.partition("\nAD_SOUND_SETTINGS=")[0]
    if selection not in VIDEO_USES:
        raise ValueError("未知普通视频用途，请刷新节点。")
    intent=next((n['inputs'] for n in (graph or {}).values() if n.get("class_type")=="DapaoAdIntent" and n.get("inputs",{}).get("on_false")==["474",0]),{})
    if (intent.get("switch") is False or intent.get("需求模式") in ("精准 · 提示词原样","精准 · 两项原样")
        or re.search(r"(?:prompt|提示词).{0,14}(?:不能改|原样|别改|不改|逐字|不许改|不要改|按原文)", text,re.I)):
        return VIDEO_USES[-1]
    if selection!=VIDEO_USES[0]:return selection
    # Stop at the first requested property; later clauses often specify overrides.
    # "只借运镜。光线换成冷蓝" must never transfer the sample lighting.
    color=r"色调|颜色|光影|色彩|打光|光色|光线|调色|光感|光照|色温|布光|色系"
    camera=r"运镜|机位|角度|推拉|镜头运动|镜头移动|镜头轨迹|摄影机运动|相机运动|镜头调度"
    request=r"(?:只|仅|光)(?:想|需要)?(?:借用|借|参考|要|学|模仿|取用|沿用|用|照搬|取|保留|跟)"
    excluded=r"(?:不要|不用|不学|不照搬|不参考|不借|别用|别学|去掉|忽略)"
    explicit=re.search(request+r"[^，。；！？,;!?\n]{0,13}?("+camera+"|"+color+r")",text)
    if explicit:
        return VIDEO_USES[3 if re.fullmatch(camera,explicit[1]) else 2]
    avoid=re.search(excluded+r"[^，。；！？,;!?\n]{0,7}?("+camera+"|"+color+r")",text)
    if avoid:
        return VIDEO_USES[2 if re.fullmatch(camera,avoid[1]) else 3]
    if re.search(r"(?:保留|沿用|直接|用上|按照|使用).{0,8}(?:原声|视频声音|原片人物|原片场景|原视频动作|视频中人物)|视频换|原片直参|动作迁移|逐帧|复刻动作|<Video \d+>",text,re.I):
        return VIDEO_USES[-1]
    return VIDEO_USES[1]

class DapaoProductReferences:
    CATEGORY = "大炮工具箱/视频"
    FUNCTION = "prepare"
    RETURN_TYPES = ("IMAGE",) * 9 + ("STRING", "IMAGE", "AUDIO", "AUDIO", "BOOLEAN", "INT", "IMAGE", "IMAGE")
    RETURN_NAMES = tuple(f"参考图{i}" for i in range(1, 10)) + ("广告需求", "视图预览", "普通视频1原声", "普通视频2原声", "有白模", "白模序号", "传入H3的普通视频1", "传入H3的普通视频2")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "product": ("IMAGE",),
            "brief": ("STRING", {"forceInput": True}),
            "width": ("INT", {"forceInput": True}),
            "height": ("INT", {"forceInput": True}),
            "产品视图": (MODES, {"tooltip": "已有四视图按等分、先行后列读取。自动模式用主图替换生成的第一格。"}),
            "附图长边上限": ("INT", {"default": 2048, "min": 256, "max": 8192, "step": 64}),
            "参考视频原声": ("BOOLEAN", {"default": True}),
            "普通视频用途": (list(VIDEO_USES),{"tooltip":"普通视频默认分析风格和节奏，不携带原商品和原声。仅借光色或仅借运镜可单选。需原片内容或原声时选原片直接参考。白模始终单独接入。"}),
        }, "optional": {
            "视频原声": ("AUDIO",), "第二视频原声": ("AUDIO",),
            **{k: ("IMAGE",) for k in ("普通视频1", "普通视频2", "白模视频")},
            "四视图生成结果": ("IMAGE", {"lazy": True}),
            **{f"附图{i}": ("IMAGE",) for i in range(2, 7)},
            **{f"参考音频{i}": ("AUDIO",) for i in range(1, 4)}
        }, "hidden":{"graph":"PROMPT","node_id":"UNIQUE_ID"}}

    def check_lazy_status(self, 产品视图, 四视图生成结果=None, **kwargs):
        return ["四视图生成结果"] if 产品视图 == MODES[1] and 四视图生成结果 is None else []

    @staticmethod
    def _single(img):
        if img is None or img.ndim != 4 or img.shape[0] != 1:
            raise ValueError("每个图片入口只接一张静态图。自动生成请接通四视图分支。")
        return img[..., :3]

    @staticmethod
    def _embedded_audio(refs, index):
        # A linked VHS lazy AUDIO socket is iterated by Comfy's cache before
        # downstream nodes run, which throws on video-only MP4s. Read the
        # selected local video after checking for a real track instead.
        import av, folder_paths, torch
        from comfy_extras.nodes_audio import f32_pcm
        graph=refs.get("graph") or {}
        key=f"普通视频{index}"
        edge=graph.get(str(refs.get("node_id")),{}).get("inputs",{}).get(key)
        if not edge or refs.get(key) is None:
            return None
        loader=graph[str(edge[0])]
        if loader.get("class_type")!="VHS_LoadVideo":
            return None
        inputs=loader["inputs"]
        path=folder_paths.get_annotated_filepath(inputs["video"])
        with av.open(path) as media:
            if not media.streams.audio:
                return None
            stream=media.streams.audio[0]
            sr=stream.codec_context.sample_rate
            fps=inputs.get("force_rate") or 24
            start=int(sr*inputs.get("skip_first_frames",0)/fps)
            stop=start+round(sr*len(refs[key])*inputs.get("select_every_nth",1)/fps)
            frames=[]
            count=0
            for frame in media.decode(streams=stream.index):
                buf=torch.from_numpy(frame.to_ndarray())
                if buf.shape[0]!=stream.channels:
                    buf=buf.view(-1,stream.channels).t()
                frames.append(buf)
                count+=buf.shape[1]
                if count>=stop:
                    break
            if count<=start:
                return None
            return {"waveform":f32_pcm(torch.cat(frames,dim=1)[:,start:stop]).unsqueeze(0),"sample_rate":sr}

    def prepare(self, product, brief, width, height, 产品视图, 附图长边上限, 参考视频原声=True, 视频原声=None, 四视图生成结果=None, 普通视频用途="原片直接参考", **refs):
        product = self._single(product)
        sheet = self._single(四视图生成结果) if 产品视图 == MODES[1] else product
        images = [product]
        if 产品视图 != MODES[0]:
            rows = 1 if 产品视图 == MODES[3] else 2
            cols = 4 // rows
            h, w = sheet.shape[1:3]
            if min(h // rows, w // cols) < 64:
                raise ValueError("四视图单格太小，请上传每格至少 64×64 的等分图。")
            images = [sheet[:, r*h//rows:(r+1)*h//rows, j*w//cols:(j+1)*w//cols].contiguous()
                      for r in range(rows) for j in range(cols)]
            if 产品视图 == MODES[1]:
                images[0] = product
        # Splitting the product into four must not push a mixed job above 12 files.
        others = sum(refs.get(k) is not None for k in (
            *(f"附图{i}" for i in range(2,7)), "普通视频1", "普通视频2", "白模视频",
            *(f"参考音频{i}" for i in range(1,4))))
        packed = len(images) + others > 12
        if packed:
            if 产品视图 == MODES[1]:
                # Preserve the original product aspect ratio in the leading cell.
                sheet = sheet.clone()
                scale = min((h//2)/product.shape[1], (w//2)/product.shape[2])
                a,b = [max(1, round(scale*v)) for v in product.shape[1:3]]
                v = F.interpolate(product.movedim(-1,1), size=(a,b), mode="area")
                top,left = (h//2-a)//2, (w//2-b)//2
                sheet[:, :h//2, :w//2] = product[:, :1, :1]
                sheet[:, top:top+a, left:left+b] = v.movedim(1,-1)
            images = [sheet]
        roles = ["上传图1对应产品 " + " ".join(f"<Picture {i+1}>" for i in range(len(images))) + "。第一张主导外观。"]
        if packed:
            roles.append("图1是一件产品的四视图合图，第一格为准。请还原为一个实物，禁止复制四宫格或多栏布局。")
        for i in range(2, 7):
            img = refs.get(f"附图{i}")
            if img is None:
                continue
            img = self._single(img)
            scale = 附图长边上限 / max(img.shape[1:3])
            if scale < 1:
                size = [max(1, round(side * scale)) for side in img.shape[1:3]]
                img = F.interpolate(img.movedim(-1, 1), size=size, mode="area").movedim(1, -1)
            images.append(img)
            roles.append(f"上传图{i}对应 <Picture {len(images)}>，按用户描述和可见内容分辨人物、场景或产品细节。")
        tracks = []
        mode=video_policy(brief,普通视频用途,refs.get("graph"))
        # Workflows saved before output sockets 15/16 existed wire raw video directly.
        graph=refs.get("graph") or {}
        if any(n.get("class_type")=="MiniMaxH3AudioConditioningT8" for n in graph.values()) and not any(edge in ([str(refs.get("node_id")),15],[str(refs.get("node_id")),16])
                  for n in graph.values() for edge in n.get("inputs",{}).values() if isinstance(edge,list)):
            mode=VIDEO_USES[-1]
        ordinary=[refs.get("普通视频1"),refs.get("普通视频2")]
        count=sum(x is not None for x in ordinary)
        separate=mode!=VIDEO_USES[-1] and count>0
        if separate:
            roles.append("AD_STYLE="+str(count)+"|"+mode)
        video_count = frames = 0
        for key in ("普通视频1", "普通视频2", "白模视频"):
            video = refs.get(key)
            if video is None:
                continue
            video_count += 1
            frames += len(video)
            if separate and key!="白模视频":
                video_count-=1
                if len(video)<48:
                    raise ValueError(f"{key}需要至少 2 秒，按 24 fps 读取。")
                continue
            role = "只参考机位与动作，替换白模外观，忽略原声" if key == "白模视频" else "按用户要求参考画面与运镜"
            roles.append(f"{key}为 <Video {video_count}>，{role}。")
            if len(video) < 48:
                raise ValueError(f"{key}需要至少 2 秒，按 24 fps 读取。")
        if frames > 360:
            raise ValueError("三段视频总长不能超过 15 秒，请选取更短的片段。")
        for index, track in enumerate((视频原声, refs.get("第二视频原声")), 1):
            if separate or not 参考视频原声:
                track = None
            elif track is None and refs.get("graph"):
                track = self._embedded_audio(refs,index)
            if track is not None:
                try:
                    if track["waveform"].shape[-1] == 0:
                        track = None
                except Exception as error:
                    if not any(msg in str(error).lower() for msg in ("does not contain any stream", "matches no streams", "buffer length (0)")):
                        raise
                    track = None
            tracks.append(track)
            if track is not None:
                number = sum(t is not None for t in tracks)
                roles.append(f"普通视频{index}自带声音为 <Audio {number}>。")
        audio = [i for i in range(1, 4) if refs.get(f"参考音频{i}") is not None]
        roles.extend(f"独立音频{i}对应 <Audio {j}>，仅作为声音参考。" for j, i in enumerate(audio, 1 + sum(t is not None for t in tracks)))
        seconds = [refs[f"参考音频{i}"]["waveform"].shape[-1] / refs[f"参考音频{i}"]["sample_rate"] for i in audio]
        if any(t < 1.99 for t in seconds) or sum(seconds) > 15.01:
            raise ValueError("独立音频每段至少 2 秒，总长不超过 15 秒。")
        if not audio:
            roles.append("没有独立参考音频。")
        text = "\n".join([f"按用户需求安排人物与声音的商业短片，画幅 {width}×{height}，{产品视图}。", *roles,
                          "用户说明：" + (brief.strip() or "根据图中可见的设计特点自主策划高端产品广告。")])
        guide = refs.get("白模视频") is not None
        return tuple(images + [None] * (9 - len(images)) + [text, sheet, *tracks, guide, video_count if guide else 0]+([None,None] if separate else ordinary))


class DapaoAdGuideFade:
    """Use the installed fade implementation on the last (silent guide) block only."""
    CATEGORY = "大炮工具箱/视频"
    RETURN_TYPES = ("MODEL",)
    RETURN_NAMES = ("白模衰减模型",)
    FUNCTION = "patch"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{"model":("MODEL",),
            "preset":(["custom","balanced","freer","early_only","full"],),
            "custom_fade_start":("FLOAT",{"default":.25,"min":0.,"max":1.,"step":.01}),
            "custom_end_strength":("FLOAT",{"default":.10,"min":0.,"max":1.,"step":.01}),
            "full_sigmas":("SIGMAS",),"白模序号":("INT",{"forceInput":True})},
            "optional":{"导演稿":("STRING",{"forceInput":True,"tooltip":"轮廓明显不符时自动减弱白模，保留实物形状。full 保持全强度。"})}}

    def patch(self,model,preset,custom_fade_start,custom_end_strength,full_sigmas,白模序号,导演稿=""):
        import nodes
        if 白模序号 < 1:
            raise ValueError("白模采样需先开启白模视频组。")
        cls = nodes.NODE_CLASS_MAPPINGS.get("MiniMaxH3ReferenceVideoFadeModelPatch")
        if cls is None:
            raise ValueError("请安装 ComfyUI-H3-ReferenceVideoFade-Dapao。")
        result, = cls().patch(model,preset,custom_fade_start,custom_end_strength,full_sigmas)
        if preset=="full":
            return (result,)
        state=result.model_options.get("h3_context_loop_reference_video_fade_state")
        if state is None or result is model or not hasattr(state,"_update"):
            raise RuntimeError("白模衰减插件版本不兼容，未修改基础模型。")
        import json
        header=导演稿.partition("\n")[0]
        fit=None
        if header.startswith("AD_SOUND_PLAN="):
            try:
                plan=json.loads(header.split("=",1)[1])
                if isinstance(plan,dict):fit=plan.get("guide_fit")
            except ValueError:
                pass
        update=state._update
        # Only the per-clone state is scoped. Both native and Sage attention read it.
        def update_guide(*args,**kwargs):
            update(*args,**kwargs)
            if len(state.reference_ranges)!=白模序号:
                raise RuntimeError("H3 视频顺序或数量发生变化，已停止以免错误衰减普通参考。")
            state.reference_ranges=state.reference_ranges[-1:]
            if fit=="DIFFERENT":
                state.current_strength*=.42
        state._update=update_guide
        return (result,)
