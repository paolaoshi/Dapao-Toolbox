import {displayGeom,clamp} from "./model.mjs";

export function makePlayer(screen,api,cache,notify){
    const layers=[...screen.querySelectorAll("video")], sound=screen.querySelector("audio");
    const all=[...layers,sound], initialized=new WeakMap(), failed=new Set();
    let ctx=null, current=0, disposed=false, playing=false, softMute=false, update=null;
    function enable(){
        if(!ctx)try{
            ctx=new AudioContext();
            for(const el of all){
                const input=ctx.createMediaElementSource(el),v=ctx.createGain();
                input.connect(v);v.connect(ctx.destination);el._tlGain=v;
            }
        }catch{ /* fallback to HTML volume */ }
        ctx?.resume().catch(()=>{});
    }
    function key(s){return [s.type,s.file,s.key].join("/");}
    function install(el,s){
        if(!s)return;
        const item=cache.get(s.id),src=item?.proxy||s;
        const tag=key(src);
        if(initialized.get(el)===tag)return;
        el.pause();el.preload="auto";initialized.set(el,tag);
        el.onerror=async()=>{
            if(disposed||initialized.get(el)!==tag||failed.has(tag))return;
            failed.add(tag);
            if(!item||item.error||item.proxy){notify("无法预览 "+s.name+"，请重新关联素材");return;}
            notify("浏览器无法直接播放，正在本机制作预览副本…",7000);
            try{
                item.proxy=await api.call("proxy",s);
                if(!disposed){notify("预览已就绪，输出仍使用原片");update?.();}
            }catch(err){if(!disposed)notify(err.message);}
        };
        el.onloadedmetadata=()=>{if(el._goal!=null)el.currentTime=el._goal;};
        el.src=api.url(src);el.load();
    }
    function move(el,sec,speed,run,force=false){
        el._goal=Math.max(0,sec);
        if(el.readyState>0&&Number.isFinite(el.duration)){
            const drift=Math.abs(el.currentTime-sec);
            if(drift>(run && !force ? .095*speed : .0007)){
                try{el.currentTime=clamp(sec,0,Math.max(0,el.duration-.0001));}catch{}
            }
        }
        el.playbackRate=speed;el.preservesPitch=true;
        if(run&&el.paused&&!el._starting && !el.error){
            el._starting=true;
            el.play().catch(err=>{if(err.name==="NotAllowedError")notify("请点击播放按钮开启声音");}).finally(()=>el._starting=false);
        }else if(!run&&!el.paused)el.pause();
    }
    function level(el,g){
        if(el._tlGain)el._tlGain.gain.value=g;
        else el.volume=clamp(g,0,1);
        el.muted=softMute||g===0;
    }
    const fade=(r,t,fps)=>Math.min(1,r.c.fadeIn?Math.max(0,t-r.start)/(r.c.fadeIn*fps):1,
        r.c.fadeOut?Math.max(0,r.end-t)/(r.c.fadeOut*fps):1);
    function show(p,m,t,run=false,force=false){
        playing=run;update=()=>show(p,m,t,playing,true);
        const f=clamp(t,0,Math.max(0,m.end-1)), fps=m.fps;
        const r=m.rows.find(a=>a.start<=f&&a.end>f);
        if(!r||!r.source){all.forEach(e=>e.pause());layers.forEach(e=>e.hidden=true);return;}
        const active=layers[current], standby=layers[1-current];
        if(active._clip!==r.c.id && standby._clip===r.c.id)current=1-current;
        const el=layers[current],next=layers[1-current],changed=el._clip!==r.c.id;
        const c=r.c,g=displayGeom(r,m,p),opacity=fade(r,f,fps);
        next.hidden=true;next.pause();next.muted=true;
        el._clip=c.id;install(el,r.source);el.hidden=false;
        el.style.width=g.width/m.w*100+"%";el.style.height=g.height/m.h*100+"%";
        el.style.left=g.cx/m.w*100+"%";el.style.top=g.cy/m.h*100+"%";
        el.style.transform=`translate(-50%,-50%) scaleX(${c.flip?-1:1}) rotate(${c.rotation}deg)`;
        el.style.opacity=c.fadePicture?opacity:1;
        level(el,c.mute||p.master.muteVideo?0:c.volume*opacity);
        move(el,c.in+(f-r.start)*c.speed/fps,c.speed,run,force||changed);
        const warm=m.rows[r.i+1];
        if(warm&&(changed||next._clip!==warm.c.id)&&warm.source){
            next._clip=warm.c.id;install(next,warm.source);move(next,warm.c.in,warm.c.speed,false);
        }
        const a=m.sounds.find(x=>x.start<=f&&f<x.end);
        if(a&&a.source){
            install(sound,a.source);level(sound,a.c.mute||p.master.muteAudio?0:a.c.volume*fade(a,f,fps));
            move(sound,a.c.in+(f-a.start)*a.c.speed/fps,a.c.speed,run,force||sound._clip!==a.c.id);
            sound._clip=a.c.id;
        }else {sound.pause();sound._clip=null;}
    }
    return {
        show,enable,
        mute(state){softMute=state;update?.();},
        ready(){const a=layers[current];return !a.error && (a.readyState<2||a.seeking);},
        pause(){playing=false;all.forEach(e=>e.pause());},
        dispose(){disposed=true;update=null;for(const el of all){el.onerror=el.onloadedmetadata=null;el.pause();el.removeAttribute("src");el.load();}ctx?.close().catch(()=>{});}
    };
}
