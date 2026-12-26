import json
"""Local commercial dialogue routing and final mix. No network or model loading."""
import math
import re
import shutil
import subprocess
import numpy as np
import torch
import torch.nn.functional as F

RATE = 32000
AUTO = "自动旁白"
NATIVE = "H3原声"
QUIET = "无人声"
MUTE = "静音"



def _tagline(brief):
    # Only high-confidence short closing copy. Avoid reading stage directions.
    named=re.search(r"(?:广告语|口号|标语|slogan)\s*[:：]\s*(?:[“「\"]([^”」\"]+)[”」\"]|([^\n；;]+))",brief,re.I)
    if named:
        return (named[1] or named[2]).strip()
    last=re.search(r"[！!。]\s*([\u4e00-\u9fff，、]{6,16}[！!])\s*$",brief)
    if not last or re.search("镜头|请|需要|配乐|配音|旁白|音乐|画面|拍摄|生成|展示|人物|角色|口播|不要|禁止|字幕|产品|参考|视频|特写|高清|广告|台词|提示词|按这|专用",last[1]):
        return ""
    return last[1] if re.search(r"你|我|每一|从此|让|此刻|生活|未来|出发|现在|自在",last[1]) else ""


def _close_copy(line, slogan):
    if not slogan or not line:
        return line
    key=slogan.rstrip("！!。.")
    if key in line:
        return line[:line.index(key)]+slogan
    sentences=re.findall(r"[^。！？!?]+[。！？!?]?",line)
    # Replace a paraphrased payoff and retain the model's opening.
    if len(sentences)>1 and (len(line)+len(slogan)>42 or
                            any(p in sentences[-1] for p in [key[i:i+2] for i in range(len(key)-1)])):
        line="".join(sentences[:-1])
    return line.rstrip()+("" if line.endswith(("。","!","！","？","?")) else "。")+slogan

class DapaoAdCopy:
    CATEGORY = "大炮工具箱/视频"
    FUNCTION = "split"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "BOOLEAN")
    RETURN_NAMES = ("H3画面和现场声", "广告台词", "声音模式", "允许配乐")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "导演稿": ("STRING", {"forceInput": True}),
            "用户说明": ("STRING", {"forceInput": True}),
            "声音": ([AUTO, NATIVE, QUIET, MUTE], {"tooltip": "自动优先读出广告文案。指定人物对白时用 H3 原声。直通提示词不强加旁白。"}),
            "手写旁白": ("STRING", {"default": "", "multiline": True, "dynamicPrompts": False}),
        },"optional":{"指定台词":("STRING",{"forceInput":True}),"原样提示词":("BOOLEAN",{"forceInput":True})}}

    def split(self, 导演稿, 用户说明, 声音, 手写旁白, 指定台词="", 原样提示词=False):
        if 指定台词 and 手写旁白.strip() and 指定台词!=手写旁白:
            raise ValueError("精准台词与手写旁白有冲突，请保留一份。")
        exact = 指定台词 or 手写旁白.strip()
        if 原样提示词:
            # Never split, strip, clean or append text to a locked prompt.
            if exact and re.search(r"<d>.+?</d>",导演稿,re.S|re.I):
                raise ValueError("原提示词已有对白，独立旁白会重叠。请只保留一处台词。")
            mode = AUTO if exact else NATIVE
            if 声音==MUTE or re.search("完全静音|全程静音|全片静音|不要任何声音|^静音$|无声视频",用户说明):
                mode=MUTE
            if exact and mode==MUTE:
                raise ValueError("静音和指定旁白有冲突，请保留一项。")
            return 导演稿,exact,mode,False
        if 指定台词 and re.search("对口型|对嘴|出镜说|出镜口播|人物开口|本人说|同步对白|面对镜头说|角色说|人物对白|开口说",用户说明):
            if 声音 in (MUTE,QUIET) or re.search("静音|不要人声|无人声",用户说明):
                raise ValueError("指定对白与静音要求冲突。")
            if len(re.findall("<d>.*?</d>",导演稿,re.S|re.I))!=1:
                raise ValueError("精准出镜需要唯一一处对白，请改用精准旁白或写完整的单句 <d>对白</d> 提示词。")
            导演稿=re.sub("<d>.*?</d>",lambda _: "<d>"+指定台词+"</d>",导演稿,flags=re.S|re.I)
            声音=NATIVE
            exact=""
        手写旁白=exact
        fields = re.split(r'(?im)^\s*(?:#+\s*)?\**voiceover_cn\**\s*[:：]\**\s*', 导演稿, maxsplit=1)
        body = fields[0].strip()
        direct = 导演稿.strip() == 用户说明.strip()
        line = fields[1].strip(' \t\r\n"“”*「」') if len(fields) > 1 else ""
        if line.casefold().strip(".。") in ("none", "无", "无旁白", "silence"):
            line = ""
        mode = 声音
        if re.search(r"完全静音|全程静音|^静音|无声视频|不要任何声音|完全无声|全片静音|[，。；, ]静音(?:[，。；, ]|$)", 用户说明):
            mode = MUTE
        elif mode == AUTO:
            if re.search(r"(?:不要|无|不加|没有|禁止|不需要|取消)\s*(?:口播|人声|旁白|配音|话外音)|纯展示|只要环境声", 用户说明):
                mode = QUIET
            elif not 手写旁白.strip() and (direct or (not line and re.search(r"<d>.+?</d>", body, re.S|re.I))):
                mode = NATIVE
        allow_music = mode != MUTE and not re.search(
            r"(?:不要|无|不加|没有|禁止|不需要|取消|去掉)(?:口播和|旁白和|人声和|背景)?(?:音乐|配乐|BGM)|只要环境声|纯人声|no music", 用户说明, re.I)
        if exact and mode != AUTO:
            raise ValueError("指定台词与当前声音模式有冲突，请选自动旁白并检查静音说明。")
        if mode != AUTO:
            line = ""
        else:
            line = exact or _close_copy(line,_tagline(用户说明))
            if not line:
                raise ValueError("广告导演未返回旁白。请换提示词种子重试，或在手写旁白输入台词。")
            if len(line) > 300:
                raise ValueError("旁白过长，请缩短文案。")
        if mode in (QUIET, MUTE, AUTO):
            body = re.sub(r"<d>.*?</d>", "", body, flags=re.I|re.S)
        return body, line, mode, bool(allow_music)


def _piano(n):
    """BWV 846, mm. 1–4, Bach-Gesellschaft edition vol. 14 (1866).
    Local piano rendering of the opening broken chords. Hold the two bass voices.
    No external performance or sound sample is used.
    """
    y = np.zeros((2, n), np.float32)
    # Original two-beat cell repeats twice in each bar.
    unit = max(0.20, (n / RATE - .45) / 64)
    for bar, notes in enumerate([(60,64,67,72,76), (60,62,69,74,77),
                                 (59,62,67,74,77), (60,64,67,72,76)]):
        for rep in (0, 8):
            for k,j in enumerate((0,1,2,3,4,2,3,4)):
                start = int((bar*16+rep+k)*unit*RATE)
                if start >= n:
                    continue
                size = min(n-start, int(RATE*2.9))
                t = np.arange(size,dtype=np.float32)/RATE
                freq = 440 * 2**((notes[j]-69)/12)
                hold = unit * (8 if k==0 else 7 if k==1 else 1.7)
                wave = np.zeros(size,np.float32)
                for partial,weight in enumerate((1,.46,.20,.105,.063,.046,.024,.012),1):
                    phi = (math.tau*freq*partial*(1+0.00011*partial**2))*t
                    wave += weight*np.sin(phi+.12*partial)*np.exp(-t*(1.3+partial*.53))
                wave *= (1-np.exp(-t*280))*np.exp(-np.maximum(t-hold,0)*5.4)
                wave *= (1.05 if k==0 else .78 if j==4 else .85)
                y[0,start:start+size] += wave*(1.08-j*.04)
                y[1,start:start+size] += wave*(.91+j*.04)
    for ms,level in [(29,.14),(51,.10),(81,.08),(114,.06),(178,.045)]:
        delay = int(ms*RATE/1000)
        y[:,delay:] += level*y[::-1,:-delay].copy()
    return y


def _stereo(a):
    x = a["waveform"].detach().float().cpu()
    if x.shape[0]!=1 or x.shape[-1]==0:
        raise ValueError("广告混音需要非空的单条音频。")
    if a["sample_rate"]!=RATE:
        x=F.interpolate(x,size=round(x.shape[-1]*RATE/a["sample_rate"]),mode="linear",align_corners=False)
    return x[0,:2].expand(2,-1).contiguous().numpy().copy()


def _gain(x, db, peak, percentile=85):
    # Active speech frames determine the target, so gaps stay quiet.
    if x.size==0:
        return x
    size = max(1,min(1600,x.shape[-1]))
    e = (x[:,:x.shape[-1]//size*size].reshape(2,-1,size)**2).mean(axis=(0,2))
    rms = max(1e-7,float(np.percentile(e,percentile))**.5)
    return x*min(10**(db/20)/rms, peak/max(float(abs(x).max()),1e-7), 16.0)


def _place_voice(x,n):
    active=np.flatnonzero(np.max(np.abs(x),axis=0)>.015*max(1e-6,float(abs(x).max())))
    if len(active)<RATE*.1:
        raise ValueError("配音节点返回空白或异常短的音频，请重试。")
    x=x[:,max(0,active[0]-1600):active[-1]+3200]
    budget=n-int((.48 if n<=RATE*8 else .70)*RATE)
    # Only shorten the quiet center of long interior pauses before changing speech rate.
    if x.shape[-1]>budget:
        hop=RATE//100
        peaks=np.max(np.abs(x[:,:x.shape[-1]//hop*hop].reshape(2,-1,hop)),axis=(0,2))
        low=np.flatnonzero(peaks<.006*max(1e-6,float(peaks.max())))
        pauses=np.split(low,np.where(np.diff(low)>1)[0]+1)
        for gap in reversed(pauses):
            if len(gap)<32 or gap[0]<10 or gap[-1]+10>=len(peaks):
                continue
            trim=min(x.shape[-1]-budget,(len(gap)-22)*hop)
            if trim<=0:break
            i=(gap[0]+11)*hop
            fade=np.linspace(0,1,hop,dtype=np.float32)
            blend=x[:,i:i+hop]*(1-fade)+x[:,i+trim:i+trim+hop]*fade
            x=np.concatenate([x[:,:i],blend,x[:,i+trim+hop:]],axis=1)
    if x.shape[-1]>budget:
        speed=x.shape[-1]/budget
        if speed>1.38:
            raise ValueError("台词超过可用片长，请缩短旁白，避免截断尾句。")
        exe=shutil.which("ffmpeg")
        if not exe:
            import imageio_ffmpeg
            exe=imageio_ffmpeg.get_ffmpeg_exe()
        out=subprocess.run([exe,"-v","error","-f","f32le","-ar",str(RATE),"-ac","2","-i","pipe:0",
                            "-af",f"atempo={speed*1.012}","-f","f32le","pipe:1"],
                           input=x.T.tobytes(),capture_output=True,check=True,timeout=20)
        x=np.frombuffer(out.stdout,np.float32).reshape(-1,2).T.copy()
    # Keep space for the closing line instead of playing all sentences in the first half.
    size=320
    rms=(x[:,:x.shape[-1]//size*size].reshape(2,-1,size)**2).mean(axis=(0,2))**.5
    silent=np.flatnonzero(rms<rms.max()*.032)
    gaps=[g for g in np.split(silent,np.where(np.diff(silent)>1)[0]+1)
          if len(g)>=12 and g[0]>40 and g[-1]<len(rms)-42]
    cuts=sorted(int(g[len(g)//2])*size for g in sorted(gaps,key=len,reverse=True)[:2])
    pad=max(0,min(int(.90*RATE),(n-x.shape[-1]-int(1.65*RATE))//max(1,len(cuts))))
    for i in reversed(cuts):
        x=np.concatenate([x[:,:i],np.zeros((2,pad),np.float32),x[:,i:]],axis=1)
    spare=n-x.shape[-1]
    if spare<0:
        raise ValueError("配音长度超限，请缩短台词。")
    start=min(int(1.35*RATE),spare//2)
    return np.pad(x,((0,0),(start,spare-start)))



# Public domain score excerpts only. No recordings or generated accompaniment.
def _cello(n):
    """Bach BWV 1007 Prelude bars 1–4, Leipzig BGA 27.1 (1879), p.59.
    https://vmirror.imslp.org/files/imglnks/usimg/f/f3/IMSLP01298-BWV1007.pdf
    Solo bowed-string rendering. Keep the final F sharp of bar four.
    Short cuts play a prefix, no new voices or notes.
    """
    bars=((43,50,59,57,59,50,59,50),(43,52,60,59,60,52,60,52),
          (43,54,60,59,60,54,60,54),(43,55,59,57,59,55,59,55))
    notes=[p for cell in bars for p in cell*2]
    notes[-1]=54
    duration=n/RATE
    step=max(.155,(duration-.42)/len(notes))
    mono=np.zeros(n,np.float32)
    for i,key in enumerate(notes):
        start=round(i*step*RATE)
        if start>=n: break
        hz=440*2**((key-69)/12)
        size=min(n-start,round(RATE*(step+.38)))
        t=np.arange(size,dtype=np.float32)/RATE
        # Body resonances, separate bow attack and string release.
        phase=2*np.pi*hz*t+.025*np.sin(2*np.pi*4.9*t)*(key>55)
        wave=np.zeros_like(t)
        for k in range(1,24):
            f=k*hz
            gain=(.55+1.25*math.exp(-((f-265)/125)**2)+.64*math.exp(-((f-540)/115)**2)
                  +.46*math.exp(-((f-980)/270)**2))*math.exp(-f/3200)/k**1.07
            wave+=gain*np.sin(k*phase+.13*k**2)
        dur=step*(1 if i%8<3 else .89)
        env=(1-np.exp(-t*75))**1.5*np.exp(-t*.9-np.maximum(t-dur,0)*(10 if key==43 else 23))
        mono[start:start+size]+=wave*env*(1.19 if i%8==0 else .92 if i%2 else 1.)
    y=np.stack([mono,mono])
    for ms,gain in [(24,.17),(47,.13),(79,.105),(117,.085),(171,.064),(246,.046),(342,.029)]:
        delta=round(RATE*ms/1000)
        y[0,delta:]+=mono[:-delta]*gain
        y[1,delta+127:]+=mono[:-(delta+127)]*gain
    t=np.arange(n)/RATE
    y*=np.minimum(1,t/.32)*np.clip((duration-t)/.84,0,1)**1.4
    return y

def _score(name,n):
    key,_,variant=name.partition("/")
    if key in RECORDINGS:
        import wave
        from pathlib import Path
        version="1" if variant=="1" else "0"
        path=Path(__file__).with_name("ad_scores")/(key+version+".wav")
        if not path.is_file():raise ValueError("电商配乐缺少文件 "+path.name+"，请补齐工具箱 ad_scores 目录。")
        with wave.open(str(path),"rb") as stream:
            if (stream.getframerate(),stream.getnchannels(),stream.getsampwidth())!=(RATE,2,2):
                raise ValueError("电商曲库格式错误："+path.name)
            raw=stream.readframes(n)
        data=np.frombuffer(raw,dtype="<i2").reshape(-1,2).T.astype(np.float32)/32768
        bed=np.zeros((2,n),np.float32)
        bed[:,:data.shape[1]]=data
        fade=min(int(RATE*.62),n//6)
        if fade:bed[:,-fade:]*=np.linspace(1,0,fade)
        return bed
    if name=="CELLO":
        return _cello(n)
    if name=="BACH":
        return _piano(n)
    buf=np.zeros((2,n),np.float32)
    if name=="NONE":
        return buf
    seconds=n/RATE
    def play(note,at,beats,unit,style):
        start=int(at*unit*RATE)
        if start>=n:
            return
        length=beats*unit
        size=min(n-start,round(RATE*(length+.8)))
        t=np.arange(size,dtype=np.float32)/RATE
        hz=440*2**((note-69)/12)
        if style=="felt":
            harmonics,attack,decay,release=(1,.32,.12,.06,.025),110,1.08,6.
        elif style=="wood":
            harmonics,attack,decay,release=(1,.05,.23,.035,.08),31,.48,12.
        else:
            harmonics,attack,decay,release=(1,.42,.06,.12,.05),230,3.9,8.
        y=np.zeros_like(t)
        for i,a in enumerate(harmonics,1):
            y+=a*np.sin(math.tau*hz*i*t)*np.exp(-decay*(1+(i-1)*.4)*t)
        y*= (1-np.exp(-attack*t))*np.exp(-release*np.maximum(t-length,0))
        pan=np.clip((note-60)*.008,-.15,.15)
        buf[0,start:start+size]+=y*(1-pan)
        buf[1,start:start+size]+=y*(1+pan)
    if name=="SATIE":
        # Erik Satie, 1ère Gymnopédie, 1888 manuscript, bars 1–4, looped introduction.
        unit=min(.99,max(.79,(seconds-.25)/round_to_phrase(seconds,6,.90)))
        for bar in range(math.ceil(seconds/unit/3)):
            bass,chord=((43,(59,62,66)),(38,(57,61,66)))[bar%2]
            play(bass,3*bar,3,unit,"felt")
            for note in chord:
                play(note,3*bar+1,2,unit,"felt")
    elif name=="JOY":
        # Beethoven, Symphony no. 9, Schott 1826, IV, Freude theme first eight bars.
        # Single melodic line raised in register, rendered with a reed timbre.
        unit=min(.61,max(.43,(seconds-.15)/(16 if seconds<11 else 32)))
        beat=0
        for end in (64,62):
            for note,beats in [(66,1),(66,1),(67,1),(69,1),(69,1),(67,1),(66,1),(64,1),
                               (62,1),(62,1),(64,1),(66,1),(66 if end==64 else 64,1.5),
                               (64 if end==64 else 62,.5),(end,2)]:
                play(note,beat,beats*.93,unit,"wood")
                beat+=beats
    elif name=="MOZART":
        # Mozart K.265, theme opening eight bars, melody only with repeat.
        unit=min(.62,max(.445,(seconds-.25)/(16 if seconds<11 else 32)))
        beat=0
        for _ in range(2):
            for note in [72,72,79,79,81,81,79,77,77,76,76,74,74,72]:
                duration=2 if beat%8==6 else 1
                play(note,beat,duration,unit,"bell")
                beat+=duration
    else:
        raise ValueError("配乐曲目未登记。")
    for ms,gain in [(35,.09),(71,.065),(122,.05),(191,.035)]:
        delay=int(ms*RATE/1000)
        buf[:,delay:]+=gain*buf[::-1,:-delay].copy()
    fade=min(n,int(.55*RATE))
    buf[:,-fade:]*=np.linspace(1,0,fade)
    return buf


def round_to_phrase(seconds,beats,unit):
    return max(1,round(seconds/(beats*unit)))*beats


SMART="智能判断"
ROUTES={SMART:"AUTO","人物开口":"TALK","独立画外音":"VO","只留现场与配乐":"ROOM","完全静音":"MUTE"}
VOICES={SMART:"AUTO","清亮女声 · Vivian":"Vivian","温柔女声 · Serena":"Serena","京味男声 · Dylan":"Dylan","年轻男声 · Dylan":"Dylan","低醇男声 · Uncle Fu":"Uncle_fu","川味男声 · Eric":"Eric"}
SCORES={SMART:"AUTO","静谧 · 萨蒂 第一号吉诺佩第":"SATIE","流动 · 巴赫 BWV 846":"BACH","昂扬 · 贝多芬 欢乐颂主题":"JOY","童趣 · 莫扎特 K.265 主题":"MOZART","弦乐 · 巴赫 大提琴组曲 BWV 1007":"CELLO","不加配乐":"NONE"}
RECORDINGS={'MOON': '月光 · 德彪西《月光》 · 竖琴与弦乐', 'FLOW': '微风 · 德彪西《第一号阿拉伯风格曲》 · 长笛与竖琴', 'DREAM': '珍藏 · 舒曼《梦幻曲》 · 小提琴与竖琴', 'FRENCH': '回望 · 柴可夫斯基《古老的法兰西歌曲》 · 单簧管与竖琴', 'WALTZ': '自信 · 勃拉姆斯《圆舞曲》Op.39 №10 · 弦乐与拨弦', 'RAG': '俏皮 · 乔普林《演艺人》 · 马林巴与拨弦', 'MARCH': '有序 · 柴可夫斯基《木偶兵进行曲》 · 拨弦与马林巴', 'RUSH': '锋芒 · 布格缪勒《阿拉伯风格曲》 · 竖琴与大提琴'}
SCORES.update({v:k for k,v in RECORDINGS.items()})


class DapaoAdSoundOptions:
    CATEGORY="大炮工具箱/视频"
    FUNCTION="prepare"
    RETURN_TYPES=("STRING","STRING")
    RETURN_NAMES=("导演需求","声音偏好")
    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "原始文案":("STRING",{"forceInput":True}),
            "说话方式":(list(ROUTES),),
            "旁白音色":(list(VOICES),{"tooltip":"默认形象片无人声。选择具体音色可启用旁白，京味与川味仅按明确要求使用。人物开口由 H3 表演。"}),
            "配乐选择":(list(SCORES),),
            "语气":("STRING",{"multiline":False,"default":"","placeholder":"留空智能安排语速、重音和停顿"}),
            "手写旁白":("STRING",{"multiline":True,"default":"","dynamicPrompts":False,"placeholder":"选填，填写后以独立旁白朗读原文"})}}

    def prepare(self,原始文案,说话方式,旁白音色,配乐选择,语气,手写旁白):
        if 旁白音色=="年轻男声 · Dylan":旁白音色="京味男声 · Dylan"
        if 手写旁白.strip() and ROUTES[说话方式] in ("ROOM","MUTE","TALK"):
            raise ValueError("手写旁白需要选智能判断或独立画外音。人物开口的原话请写在文案中。")
        opts={"mode":ROUTES[说话方式],"speaker":VOICES[旁白音色],"music":SCORES[配乐选择],"tone":语气.strip(),"manual":手写旁白.strip()}
        slogan=_tagline(原始文案)
        if slogan:opts["tagline"]=slogan
        cfg=json.dumps(opts,ensure_ascii=False)
        text=原始文案.strip() or "根据主图和参考自主策划有声商品短片。"
        return text+"\nAD_SOUND_SETTINGS="+cfg,cfg


class DapaoAdVoiceDirector:
    CATEGORY="大炮工具箱/视频"
    FUNCTION="direct"
    RETURN_TYPES=("STRING","STRING","STRING","BOOLEAN","STRING","STRING","STRING","STRING")
    RETURN_NAMES=("H3画面和现场声","独立旁白","混音模式","允许配乐","音色","演绎指令","曲目","声音方案")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{k:(t,{"forceInput":True}) for k,t in [
            ("导演稿","STRING"),("用户说明","STRING"),("指定台词","STRING"),("原样提示词","BOOLEAN"),("声音偏好","STRING")]}}

    def direct(self,导演稿,用户说明,指定台词,原样提示词,声音偏好):
        opts=json.loads(声音偏好)
        manual=opts["manual"]
        if manual and 指定台词 and manual!=指定台词:
            raise ValueError("精准台词和手写旁白不一致，请保留一份。")
        exact=manual or 指定台词
        if 原样提示词:
            plan={"mode":"VO" if exact else "NATIVE","music":"NONE","reason":"保留原始提示词。"}
            if opts["mode"]=="MUTE" or re.search("完全静音|全片静音|全程静音|不要任何声音",re.sub(r"(?:不要|不用|别|取消)(?:完全|全片|全程)?静音","",用户说明)):
                plan["mode"]="MUTE"
            if opts["music"] not in ("AUTO","NONE"):
                plan["music"]=opts["music"]
            if exact and re.search(r"<d>.*?</d>",导演稿,re.S|re.I):
                raise ValueError("原样提示词已含对白，请勿同时指定独立旁白。")
        else:
            header=re.search(r"(?m)^AD_SOUND_PLAN=(\{[^\n]*\})$",导演稿)
            if not header:
                raise ValueError("未收到声音方案，请刷新大炮 LLM 电商 Skill 和工具箱后重试。")
            plan=json.loads(header[1])
            导演稿=导演稿[:header.start()]+导演稿[header.end():]
        if 指定台词 and plan["mode"]=="ROOM" and opts["mode"]=="AUTO" and not re.search(r"不要人声|无人声|不要旁白|无旁白|不要口播|只留现场|只有环境声|无配音|不需要人声",用户说明):
            plan["mode"]="VO"
            plan["reason"]="精准台词 · 按原文朗读。"
            if opts["speaker"]=="AUTO":plan["speaker"]="Serena"
        mode=plan["mode"]
        if mode in ("ROOM","MUTE") and exact:
            raise ValueError("指定台词与静音或无人声要求冲突，请在 #474 和 #725 保留一种要求。")
        music=plan.get("music","NONE") if mode!="MUTE" else "NONE"
        if music not in SCORES.values() or music=="AUTO":
            music="NONE"
        speaker=opts["speaker"] if opts["speaker"]!="AUTO" else plan.get("speaker","Serena")
        if speaker not in VOICES.values() or speaker=="AUTO":
            raise ValueError("未登记的配音音色。")
        tone=plan.get("tone") or opts["tone"] or "自然平静，语速适中，句末收住。"
        if mode=="VO" and speaker not in ("Dylan","Eric") and not plan.get("foreign") and "普通话" not in tone:
            tone="标准普通话，清晰自然，不带地方口音。"+tone
        if 原样提示词:
            body,line=导演稿,exact
        else:
            parts=re.split(r'(?im)^\s*(?:#+\s*)?\**voiceover_cn\**\s*[:：]\**\s*',导演稿,maxsplit=1)
            body=parts[0].strip()
            line=parts[1].strip(' \t\r\n"“”*「」') if len(parts)>1 else ""
            if line.lower().strip(".。") in ("none","无","无旁白","silence"):
                line=""
            if re.search(r'(?im)^non_diegetic_music\s*[:：]',body):
                body=re.split(r'(?im)^non_diegetic_music\s*[:：]',body,maxsplit=1)[0].rstrip()+"\nnon_diegetic_music:\nNone."
            # Local score is added after video generation. Keep H3 limited to dialogue and Foley.
            if "overall_soundscape:" in body:
                visuals,sound=body.split("overall_soundscape:",1)
                ambient=sound.split("non_diegetic_music:",1)[0].strip()
                sentences=re.split(r"(?<=[.!?])\s+",ambient)
                allowed=[s for s in sentences if "<d>" in s or not re.search(
                    r"\b(?:music|melody|instrumental|orchestra|musical|backing track|brass instrument|piano|synthesizer|soundtrack|score|strings swell|drum beat|trumpet|flute|violin)\b",s,re.I)]
                bed=" ".join(allowed) or "Natural location ambience and synchronous object sounds."
                body=visuals.rstrip()+"\n\noverall_soundscape:\n"+bed+" No generated music."
                if mode in ("VO","ROOM","MUTE"):
                    body+=" Only location and action sounds, no voices."
                body+="\nnon_diegetic_music:\nNone."
            if mode=="TALK":
                dialogs=re.findall(r'<d>(.*?)</d>',body,re.S|re.I)
                if len(dialogs)==1:
                    spoken=exact or _close_copy(dialogs[0].strip(),_tagline(用户说明))
                    if not spoken:
                        raise ValueError("出镜台词为空，请给出一句原话。")
                    body=re.sub(r'<d>.*?</d>',lambda m:'<d>'+spoken+'</d>',body,flags=re.I|re.S)
                elif len(dialogs)==2 and not exact:
                    spoken=" / ".join(x.strip() for x in dialogs)
                    if _tagline(用户说明):
                        lines=[dialogs[0],_close_copy(dialogs[-1],_tagline(用户说明))]
                        sequence=iter(lines)
                        body=re.sub(r'<d>.*?</d>',lambda m:'<d>'+next(sequence)+'</d>',body,flags=re.I|re.S)
                        spoken=" / ".join(lines)
                elif not dialogs and (exact or line) and opts["mode"]=="AUTO" and not re.search("开口|对嘴|口型|出镜|亲口说",用户说明):
                    mode="VO"
                    plan["reason"]="未得到可定位的对白段，使用独立旁白。"
                else:
                    raise ValueError("请核对对白数量，精准台词只允许一句，自动模式最多两句，请缩短台词或改用独立画外音。")
            if mode!="TALK":
                body=re.sub(r"<d>.*?</d>","",body,flags=re.I|re.S)
            if mode=="VO":
                line=exact or _close_copy(line,_tagline(用户说明))
                if not line or len(line)>300:
                    raise ValueError("旁白缺失或过长，请缩短文案或在声音偏好中指定原句。")
            else:
                line=""
        route={"VO":AUTO,"TALK":NATIVE,"NATIVE":NATIVE,"MUTE":MUTE,"ROOM":QUIET}[mode]
        if mode=="VO":
            label="画外音 · "+next(k for k,v in VOICES.items() if v==speaker)
        elif mode=="TALK":
            label="H3 人物开口 · "+spoken
        else:
            label={"ROOM":"保留现场声，无额外人声","MUTE":"静音","NATIVE":"H3 原声直通"}[mode]
        report=[label]
        if plan.get("product"):report.append("主图品类 · "+plan["product"])
        if plan.get("audience"):report.append("主要受众 · "+plan["audience"])
        if mode in ("TALK","VO"):
            report.append(tone)
        if mode!="MUTE":
            report.append(next(k for k,v in SCORES.items() if v==music))
        if music in RECORDINGS:
            ver=int(plan.get("section")==1)
            report[-1]+=(" · 中段" if ver else " · 开头")
            music+="/"+str(ver)
            if plan.get("selection"):report.append("选曲依据 · "+plan["selection"])
        if plan.get("creative_note"):report.append(plan["creative_note"])
        if plan.get("emotion"):report.append("情绪动机 · "+plan["emotion"])
        card=plan.get("buyer_card",{})
        if card:
            for name,key in [("谁会选","buyer"),("顾虑","friction"),("商品依据","evidence"),("购买理由","payoff"),("开场","opening"),("实拍证明","proof"),("落点","finish")]:
                if card.get(key):report.append(name+" · "+card[key])
            if plan.get("editor_fallback"):report.append("候选稿转交导演复核。"+plan.get("review_notes",""))
        if plan.get("beat"):report.append(plan["beat"])
        if plan.get("reason"):report.append(plan["reason"])
        if plan.get("fallback"):report.append("模型未输出完整方案，已按文案匹配。")
        return body,line,route,music!="NONE",speaker,tone,music,"\n".join(report)

def _speech_duck(speech):
    """Anticipate words by ~100ms and recover gently over phrase breaks."""
    n=speech.shape[-1]
    hop=RATE//50
    frames=np.arange(0,n,hop)
    power=np.mean(speech*speech,axis=0)
    rms=np.sqrt(np.add.reduceat(power,frames)/np.minimum(hop,n-frames))
    ref=max(.001,float(np.percentile(rms,96)))
    activity=np.clip((rms/ref-.085)/.24,0,1)
    # Bridge short gaps between syllables and avoid pumping on consonants.
    extended=np.pad(activity,(9,5))
    gate=np.maximum.reduce([extended[k:k+len(activity)] for k in range(15)])
    for j in range(1,len(gate)):
        gate[j]=max(gate[j],gate[j-1]*.935)
    gate=np.convolve(np.pad(gate,(3,3),mode="edge"),np.ones(7)/7,mode="valid")
    return (.62-.42*np.interp(np.arange(n),frames,gate)).astype(np.float32)


class DapaoAdAdaptiveMix:
    CATEGORY = "大炮工具箱/视频"
    FUNCTION = "mix"
    RETURN_TYPES = ("AUDIO",)
    RETURN_NAMES = ("广告成片声音",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required":{
            "现场声": ("AUDIO",), "时长": ("FLOAT", {"forceInput":True}),
            "模式": ("STRING", {"forceInput":True}),
            "允许配乐": ("BOOLEAN", {"forceInput":True}),
            "启用配乐": ("BOOLEAN", {"default":True,"tooltip":"按声音方案混入所选公版曲目，关闭可单听人声和环境。"}),
            "配乐电平": ("FLOAT",{"default":-23.0,"min":-60.0,"max":-12.0,"step":1.}),
            "旁白电平": ("FLOAT",{"default":-16.0,"min":-32.0,"max":-10.0,"step":1.}),
            "现场声电平": ("FLOAT",{"default":-32.0,"min":-60.0,"max":-12.0,"step":1.}),
        },"optional":{"广告配音":("AUDIO",{"lazy":True}),"曲目":("STRING",{"forceInput":True})}}

    def check_lazy_status(self, 模式, 广告配音=None, **kwargs):
        return ["广告配音"] if 模式==AUTO and 广告配音 is None else []

    def mix(self, 现场声, 时长, 模式, 允许配乐, 启用配乐, 配乐电平, 旁白电平, 现场声电平, 广告配音=None, 曲目="BACH"):
        n=round(RATE*时长)
        y=np.zeros((2,n),np.float32)
        if 模式!=MUTE:
            room=_stereo(现场声)[:,:n]
            native=模式==NATIVE
            y[:,:room.shape[1]]=_gain(room,旁白电平 if native else 现场声电平, .76 if native else .105,98 if native else 85)
            speech=y if native else None
            if 模式==AUTO:
                if 广告配音 is None:
                    raise ValueError("请连接广告配音节点。")
                speech=_gain(_place_voice(_stereo(广告配音),n),旁白电平,.78)
                y+=speech
            if 启用配乐 and 允许配乐:
                bed=_gain(_score(曲目,n),配乐电平,.36)
                if speech is not None:
                    bed*=_speech_duck(speech)
                y+=bed
            y[:,:320]*=np.linspace(0,1,320)
            y[:,-6400:]*=np.linspace(1,0,6400)
            y*=min(1,.915/max(float(abs(y).max()),1e-7))
        return ({"waveform":torch.from_numpy(y).unsqueeze(0),"sample_rate":RATE},)

class DapaoAdMix(DapaoAdAdaptiveMix):
    """Compatibility for saved canvases with the earlier piano switch."""
    @classmethod
    def INPUT_TYPES(cls):
        cfg=super().INPUT_TYPES()
        cfg["required"]={("钢琴配乐" if k=="启用配乐" else k):v for k,v in cfg["required"].items()}
        cfg["optional"].pop("曲目")
        return cfg
    def mix(self,现场声,时长,模式,允许配乐,钢琴配乐,配乐电平,旁白电平,现场声电平,广告配音=None):
        return super().mix(现场声,时长,模式,允许配乐,钢琴配乐,配乐电平,旁白电平,现场声电平,广告配音)
