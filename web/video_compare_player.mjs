const el = (tag, cls, text) => {
    const item = document.createElement(tag);
    if (cls) item.className = cls;
    if (text) item.textContent = text;
    return item;
};
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const stamp = value => Math.floor(value / 60) + ":" + (value % 60).toFixed(1).padStart(4,"0");
const modes = {split:"滑动对比", horizontal:"左右排列", vertical:"上下排列", before:"只看 A", result:"只看 B"};

export function createPlayer(state, actions) {
    const root = el("div","dp-vcompare");
    const stage = el("div","stage"), surface = el("div","surface");
    const panes = [el("div","pane"), el("div","pane")];
    const videos = panes.map((pane,i) => {
        const video = el("video"); video.muted = true; video.playsInline = true; video.preload = "metadata";
        video.setAttribute("aria-label",i ? "生成视频" : "原视频"); pane.append(video); return video;
    });
    const line = el("div","divider"), knob = el("div","knob","↔"), empty = el("span","empty","连接或选择两段视频");
    surface.append(...panes,line,knob,empty); stage.append(surface); root.append(stage);
    const bar = () => { const b = el("div","bar"); root.append(b); return b; };
    const button = (parent,label,click) => {
        const b = el("button","",label); b.type="button"; b.onclick=click; parent.append(b); return b;
    };
    const sources = bar(), toolbar = bar(), transport = bar();
    const stateMessage = el("div","status"); stateMessage.setAttribute("role","status");
    const records = [null,null], urls = ["",""];
    let sync = true, loop = false, audible = -1, pixel = false, exporting = false, generation = 0, joint = false, buffering = false, starting = false;
    const order = () => state.swapped ? [1,0] : [0,1];
    const sourceButtons = [0,1].map(i => {
        const b=button(sources,"",()=>actions.pick(order()[i])); b.className="source"; return b;
    });
    const mode=el("select"); mode.setAttribute("aria-label","对比方式");
    for(const [key,label] of Object.entries(modes)) mode.add(new Option(label,key));
    mode.value=state.mode; toolbar.append(mode);
    mode.onchange=()=>{state.mode=mode.value; layout();};
    button(toolbar,"交换 A/B",()=>{state.swapped=!state.swapped;layout();});
    const angle=el("input");angle.type="range";angle.min="-90";angle.max="90";angle.value=state.angle;
    angle.setAttribute("aria-label","分隔角度");angle.title="分隔角度";toolbar.append(angle);
    angle.oninput=()=>{state.angle=Number(angle.value);layout();};
    const reset=button(toolbar,"复位",()=>{state.position=50;state.angle=0;angle.value=0;layout();});
    async function enlarge(actual) {
        try {
            if(document.fullscreenElement===root && pixel===actual){await document.exitFullscreen();return;}
            pixel=actual;if(document.fullscreenElement!==root)await root.requestFullscreen(); layout();
        } catch {stateMessage.textContent="当前浏览器无法进入全屏";}
    }
    button(toolbar,"放大",()=>enlarge(false));button(toolbar,"1:1",()=>enlarge(true));
    const save=button(toolbar,"导出 MP4",async()=>{
        exporting=true;layout();stateMessage.textContent="正在合并两段视频…";
        try { await actions.exportPair(...order().map(i=>records[i]),state.mode);stateMessage.textContent="对比视频已导出"; }
        catch(e){stateMessage.textContent=e.message;}finally{exporting=false;layout();}
    });
    const syncButton=button(transport,"同步播放",()=>{pause();sync=!sync;layout();});
    const sound=[0,1].map(i=>button(transport,"",()=>{const n=order()[i];audible=audible===n?-1:n;layout();}));
    const repeat=button(transport,"循环",()=>{loop=!loop;layout();});
    const duration = i => Number.isFinite(videos[i].duration) && urls[i] ? videos[i].duration : 0;
    const active = () => [0,1].filter(i=>urls[i]);
    const waitingText = "正在缓冲两路视频…";
    function pause() {
        generation++; joint=false; buffering=false; starting=false;
        videos.forEach(v=>v.pause());
        if(stateMessage.textContent===waitingText)stateMessage.textContent="";
        times();
    }
    const lengthFor = ids => ids.length ? Math.min(...ids.map(duration)) : 0;
    function seek(ids,t) {
        for(const i of ids) {
            if(!duration(i))continue;
            const target=clamp(t,0,duration(i));
            if(Math.abs(videos[i].currentTime-target)>.002)videos[i].currentTime=target;
        }
    }
    async function start(ids) {
        const token=++generation;
        starting=true;
        if(joint)stateMessage.textContent=waitingText;
        times();
        try {
            await Promise.all(ids.map(i=>videos[i].play()));
            if(token===generation)stateMessage.textContent="";
        } catch(error) {
            if(token!==generation)return;
            pause();
            if(error.name==="NotAllowedError")stateMessage.textContent="浏览器阻止了播放，请点击播放按钮重试。";
            else if(error.name==="NotSupportedError")stateMessage.textContent="浏览器无法解码这段视频。";
            else stateMessage.textContent="播放已中断，可点击重试（"+error.name+"）。";
        } finally {
            if(token===generation){starting=false;times();}
        }
    }
    function toggle(ids) {
        if(!ids.length)return;
        if((joint&&(starting||buffering))||ids.some(i=>!videos[i].paused)){
            if(sync)pause();else videos[ids[0]].pause();
            return;
        }
        const end=lengthFor(ids), t=videos[ids[0]].currentTime;
        if(sync||t>=end-.03)seek(ids,t>=end-.03?0:t);
        joint=sync;stateMessage.textContent="";
        ids.forEach(i=>{videos[i].preload="auto";});
        if(joint && ids.some(i=>videos[i].readyState<3 || videos[i].seeking)){
            buffering=true;stateMessage.textContent=waitingText;times();
            return;
        }
        return start(ids);
    }
    const timelines=[-1,0,1].map(index=>{
        const row=el("div","timeline");root.append(row);
        const ids=()=>index===-1?active():[order()[index]];
        const label=index===-1?"同步":index===0?"A":"B";
        const play=button(row,"▶",()=>toggle(ids()));play.setAttribute("aria-label","播放或暂停 "+label);
        row.append(el("span","",label));
        const slider=el("input");slider.type="range";slider.min=0;slider.step=.01;slider.setAttribute("aria-label",label+"播放进度");
        slider.oninput=()=>seek(ids(),Number(slider.value));const time=el("output");row.append(slider,time);
        return {row,play,ids,slider,time};
    });
    root.append(stateMessage);
    function times() {
        timelines.forEach(({row,play,ids,slider,time},index)=>{
            row.hidden=sync ? index!==0 : index===0;
            if(row.hidden)return;const tracks=ids(),end=lengthFor(tracks),t=videos[tracks[0]]?.currentTime||0;
            slider.disabled=play.disabled=!end;slider.max=end||1;slider.value=t;
            play.textContent=((index===0&&joint&&(starting||buffering))||tracks.some(i=>!videos[i].paused))?"Ⅱ 暂停":"▶ 播放";time.textContent=stamp(Math.min(t,end))+" / "+stamp(end);
        });
    }
    function layout() {
        const [a,b]=order(), m=!urls[a]?"result":!urls[b]?"before":state.mode;
        const pair=Boolean(urls[a]&&urls[b]),split=pair&&m==="split";
        empty.hidden=Boolean(urls[a]||urls[b]);angle.hidden=reset.hidden=!split;
        save.hidden=!["horizontal","vertical"].includes(state.mode);save.disabled=!pair||exporting;
        line.hidden=knob.hidden=!split;syncButton.textContent=sync?"同步播放":"独立播放";syncButton.setAttribute("aria-pressed",sync);
        repeat.setAttribute("aria-pressed",loop);
        const ratios=videos.map(v=>v.videoWidth/v.videoHeight||1);
        const fraction=ratios[a]/(ratios[a]+ratios[b])*100;
        const heightFraction=ratios[b]/(ratios[a]+ratios[b])*100;
        const natural=videos[m==="before"?a:b];let pw=natural.videoWidth||640,ph=natural.videoHeight||360;
        if(m==="horizontal"){ph=videos[a].videoHeight||ph;pw=ph*(ratios[a]+ratios[b]);}
        if(m==="vertical"){pw=videos[a].videoWidth||pw;ph=pw*(1/ratios[a]+1/ratios[b]);}
        const actual=pixel&&document.fullscreenElement===root;
        stage.classList.toggle("pixel",actual);
        surface.style.width=actual?pw+"px":"100%";surface.style.height=actual?ph+"px":"100%";
        for(const [side,i] of [a,b].entries()){
            const letter=side?"B":"A", file=records[i]?.filename;
            sourceButtons[side].textContent=letter+" · "+(file||"选择视频");sourceButtons[side].title=actions.connected(i) ? "已连接上游 · "+(file||"等待视频") : "选择本地视频";
            sourceButtons[side].disabled=actions.connected(i);
            sound[side].textContent=letter+" 声音";sound[side].disabled=!urls[i];sound[side].setAttribute("aria-pressed",audible===i);
            videos[i].muted=audible!==i;videos[i].loop=loop&&!sync;
            const pane=panes[i];pane.hidden=!urls[i]||((m==="before"&&side===1)||(m==="result"&&side===0));
            const s=pane.style;s.inset="0";s.zIndex=split&&side===0?"1":"0";s.clipPath="";
            if(m==="horizontal"){if(side)s.left=fraction+"%";else s.right=(100-fraction)+"%";}
            if(m==="vertical"){if(side)s.top=heightFraction+"%";else s.bottom=(100-heightFraction)+"%";}
        }
        if(split){
            const w=surface.clientWidth,h=surface.clientHeight;if(!w||!h)return;
            const rad=state.angle*Math.PI/180,nx=Math.cos(rad),ny=Math.sin(rad),span=Math.abs(nx)*w+Math.abs(ny)*h;
            const offset=(state.position/100-.5)*span;
            const dist=([x,y])=>(x-w/2)*nx+(y-h/2)*ny-offset;
            const corners=[[0,0],[w,0],[w,h],[0,h]],poly=[],cross=[];
            corners.forEach((p,i)=>{const q=corners[(i+1)%4],d=dist(p),e=dist(q);if(d<=0)poly.push(p);
                if((d<=0)!==(e<=0)){const t=d/(d-e),v=[p[0]+t*(q[0]-p[0]),p[1]+t*(q[1]-p[1])];poly.push(v);cross.push(v);}});
            panes[a].style.clipPath=poly.length>=3?"polygon("+poly.map(([x,y])=>(x/w*100)+"% "+(y/h*100)+"%").join(",")+")":"inset(0 100% 0 0)";
            if(cross.length===2){const [[x,y],[x2,y2]]=cross;Object.assign(line.style,{left:x+"px",top:y+"px",width:Math.hypot(x2-x,y2-y)+"px",transform:"rotate("+Math.atan2(y2-y,x2-x)+"rad)",zIndex:2});
                Object.assign(knob.style,{left:(x+x2)/2+"px",top:(y+y2)/2+"px",zIndex:3});}
            else line.hidden=knob.hidden=true;
        }
        times();
    }
    function drag(e){const r=surface.getBoundingClientRect(),angle=state.angle*Math.PI/180,nx=Math.cos(angle),ny=Math.sin(angle);
        state.position=clamp(50+100*((e.clientX-r.left-r.width/2)*nx+(e.clientY-r.top-r.height/2)*ny)/(Math.abs(nx)*r.width+Math.abs(ny)*r.height),0,100);layout();}
    surface.onpointerdown=e=>{if(state.mode==="split"&&active().length===2){surface.setPointerCapture(e.pointerId);drag(e);}};
    surface.onpointermove=e=>{if(surface.hasPointerCapture(e.pointerId))drag(e);};
    surface.ondblclick=()=>enlarge(false);
    surface.tabIndex=0;surface.setAttribute("aria-label","对比分隔线，方向键调整");
    surface.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();state.position=clamp(state.position+(e.key==="ArrowLeft"?-1:1),0,100);layout();}};
    const stopAtEnd=()=>{if(!joint)return;const ids=active();pause();if(loop){seek(ids,0);void toggle(ids);}else seek(ids,lengthFor(ids));};
    videos.forEach((v,i)=>{
        for(const name of ["loadedmetadata","durationchange","emptied"])v.addEventListener(name,layout);
        for(const name of ["play","pause","seeked"])v.addEventListener(name,times);
        v.addEventListener("timeupdate",()=>{if(joint&&!starting&&!buffering&&!v.paused&&i===active()[0]&&!v.seeking){
            const ids=active();if(v.currentTime>=lengthFor(ids)-.025)stopAtEnd();
            else for(const j of ids)if(j!==i&&!videos[j].seeking&&Math.abs(videos[j].currentTime-v.currentTime)>.1)videos[j].currentTime=v.currentTime;
        }times();});
        v.addEventListener("waiting",()=>{
            if(!joint || starting || buffering || !active().some(j=>videos[j].readyState<3))return;
            buffering=true;stateMessage.textContent=waitingText;videos.forEach(item=>item.pause());times();
        });
        const resumeWhenReady=()=>{
            if(!joint || !buffering || !active().every(j=>videos[j].readyState>=3))return;
            if(active().some(j=>videos[j].seeking))return;
            buffering=false;void start(active());
        };
        v.addEventListener("canplay",resumeWhenReady);
        v.addEventListener("seeked",resumeWhenReady);
        v.addEventListener("ended",stopAtEnd);
        v.addEventListener("error",async()=>{
            const failed=urls[i];
            if(!failed)return;
            pause(); stateMessage.textContent="正在尝试创建兼容预览…";
            const ok=await actions.fallback?.(records[i]);
            if(!ok&&failed===urls[i])stateMessage.textContent="视频无法预览，请检查文件或重新选择。";
        });
    });
    const visibility=()=>{if(document.hidden)pause();};
    document.addEventListener("visibilitychange",visibility);document.addEventListener("fullscreenchange",layout);
    const observer=new ResizeObserver(layout);observer.observe(stage);
    for(const event of ["pointerdown","pointermove","pointerup","mousedown","click","dblclick","wheel","keydown"])root.addEventListener(event,e=>e.stopPropagation());
    layout();
    return {root,layout,setMedia(i,record,url){records[i]=record;if(url===urls[i])return;
        pause();audible=-1;urls[i]=url;stateMessage.textContent="";
        if(url)videos[i].src=url;else videos[i].removeAttribute("src");videos[i].load();layout();},
        destroy(){observer.disconnect();document.removeEventListener("visibilitychange",visibility);document.removeEventListener("fullscreenchange",layout);pause();
            videos.forEach(v=>{v.removeAttribute("src");v.load();});}};
}
