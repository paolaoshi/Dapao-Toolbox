"""Ad brief routing. Locked text comes exclusively from the user, never a model reply."""
import re

MODES = ["智能识别", "精准 · 提示词原样", "精准 · 台词原样", "精准 · 两项原样"]
PROMPT = r"(?:提示词|prompt)"
SPEECH = r"(?:台词|对白|口播(?:词)?|旁白|配音稿|广告语|文案)"
KEEP = (r"(?:不(?:能|要|许|得|可|允许|用|需要)?(?:再|做任何|有任何|擅自|随意)?(?:改(?:动|写|变)?|修改|优化|润色|调整|变动)|"
        r"禁止(?:改动|修改|改写|优化)|一字(?:也|都)?(?:别|不能|不许|不要|不)改|别改|原样|照读|照念|逐字|"
        r"(?:就|必须)?(?:要)?按(?:照)?(?:这个|这句|这段|原文|原话|原句)(?:来)?(?:说|念|读|写|配音|执行|生成)|保持不变|一字不差)")
QUOTE = re.compile(r'“([^”]+)”|「([^」]+)」|『([^』]+)』|"([^"]+)"|‘([^’]+)’', re.S)
HEAD = r"(?:这个|这段|以下|下面的|这句|我的|这条)?"
TAIL = r"(?:了|来|读|朗读|念|说|输出|使用|执行|生成|配音)*"
def _marker(noun):
    return re.compile(HEAD + noun + r"\s*(?:请|必须|一定|就|要|字句|内容|绝对|给我|严格|完全|一个字|都|也|，|,| ){0,9}" + KEEP + TAIL +
                      r"|(?:请)?"+KEEP+ r"\s*" + HEAD + noun, re.I)
P, S = _marker(PROMPT), _marker(SPEECH)
SAY = re.compile(r"(?:逐字(?:朗读|念|说|读)|一字不差地说|照着念|原话照读|按原话说|就说这句|原封不动地说|这句(?:话)?(?:就要|就|要)?按(?:这个|原话)说)")
BOTH = re.compile(PROMPT+r"\s*(?:和|与|及|、)\s*"+SPEECH+r"(?:都|均)?"+KEEP,re.I)
DIALOGUE = re.compile("对口型|对嘴|出镜说|出镜口播|人物开口|本人说|同步对白|面对镜头说|角色说|人物对白|开口说")


def _quoted(match):
    return next(x for x in match.groups() if x is not None)


def _target(raw, marker, noun, label, both):
    # Prefer a quote immediately following the directive, or a labeled payload.
    if marker:
        tail = raw[marker.end():].lstrip(" \t：:,，。！!\r\n")
        q = QUOTE.match(tail)
        if q:
            return _quoted(q)
        if both and tail and re.match(r"[\s：:,，。\n！!]", raw[marker.end():]):
            value = tail.splitlines()[0]
            if not re.match(r"(?:提示词|台词|口播|旁白)\s*[:：]",value):
                return value
        before = raw[:marker.start()].rstrip(" \t，,:：\n")
        quotes = list(QUOTE.finditer(before))
        if quotes and quotes[-1].end()==len(before) and not both:
            return _quoted(quotes[-1])
    field = re.search(r"(?:^|[\n；;，,。])\s*"+noun+r"\s*[：:]\s*(.+?)(?=\n\s*(?:"+PROMPT+"|"+SPEECH+r")\s*[：:]|\Z)", raw, re.S|re.I)
    if field:
        val=field[1].strip()
        for m in (P,S):
            val=m.sub("",val).rstrip("，,；; \t\n")
        q = QUOTE.match(val)
        if q:
            return _quoted(q)
        if val:
            return val
    if marker and not both:
        if tail and re.match(r"[\s：:,，。\n！!]",raw[marker.end():]):
            return tail
        if before and not tail.strip("！!？?。.") and not re.fullmatch(r"(?:请|帮我|注意|要求|我希望|我要求)",before):
            return before
    raise ValueError(f"已识别{label}锁定，请在 #474 明确写 {label}：“原文”。两项锁定请分两行填写。")


def resolve(raw, mode, enabled=True):
    if enabled and mode==MODES[1] and raw.strip():
        return raw,""
    if not enabled:
        if not raw.strip():
            raise ValueError("请在 #474 填入要直通的完整提示词。")
        return raw, ""
    # A character saying “提示词不能改” is dialogue, not a new directive.
    visible = QUOTE.sub(lambda m:"_"*len(m[0]),raw)
    p,s = P.search(visible), S.search(visible) or SAY.search(visible)
    both = BOTH.search(visible) or mode==MODES[3] or (p and s)
    lock_p,lock_s = bool(p or both or mode==MODES[1]), bool(s or both or mode==MODES[2])
    if mode==MODES[2] and not s and re.search(r"(?:^|[，。\n；])"+SPEECH+r"\s*[:：]",raw):
        return None, _target(raw,None,SPEECH,"台词",False)
    if not raw.strip() and (lock_p or lock_s):
        raise ValueError("精准需求需要原文，请在 #474 填写。")
    if lock_p and lock_s:
        return _target(raw,p,PROMPT,"提示词",True),_target(raw,s,SPEECH,"台词",True)
    if lock_p:
        return _target(raw,p,PROMPT,"提示词",False) if p else raw, ""
    if lock_s:
        return None, _target(raw,s,SPEECH,"台词",False) if s or re.match(SPEECH+r"\s*[:：]",raw) else raw
    return None,""


class DapaoAdIntent:
    CATEGORY = "大炮工具箱/视频"
    FUNCTION = "route"
    RETURN_TYPES = ("STRING","STRING","BOOLEAN","STRING")
    RETURN_NAMES = ("导演稿","指定台词","原样提示词","需求识别")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "on_false":("STRING",{"forceInput":True,"display_name":"用户原文"}),
            "switch":("BOOLEAN",{"default":True,"label_on":"智能与精准","label_off":"直接传原文"}),
            "需求模式":(MODES,{"tooltip":"自动识别不能改、原样、按这个说等表达。手动锁定时可直接输入原文，两项锁定请分行标明提示词和台词。"})},
            "optional":{"on_true":("STRING",{"forceInput":True,"lazy":True,"display_name":"大炮导演稿"})}}

    def check_lazy_status(self,on_false,switch,需求模式,on_true=None):
        prompt,_=resolve(on_false,需求模式,switch)
        return ["on_true"] if prompt is None and on_true is None else []

    def route(self,on_false,switch,需求模式,on_true=None):
        prompt,line=resolve(on_false,需求模式,switch)
        locked=prompt is not None
        if locked:
            if not prompt.strip():
                raise ValueError("需要原样提示词，请填写原文。")
            text,goal=prompt,"跳过改写，保留用户提示词。"
        else:
            if not on_true:
                raise ValueError("请连接大炮电商导演节点。")
            text = on_true
            m = re.search(r"(?im)^\s*intent_cn\s*[:：]\s*([^\r\n]+)", text)
            goal = m[1].strip() if m else "按商品图、人物和文案规划场景。"
            if m:
                text=text[:m.start()]+"\n"+text[m.end():]
        return text,line,locked,("精准台词 · " if line else "")+goal
