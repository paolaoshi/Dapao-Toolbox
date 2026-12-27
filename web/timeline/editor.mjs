import {icon,btn,esc} from "./icons.mjs";
import {shell,shortcuts,inspector,library} from "./view.mjs";
import {makePlayer} from "./player.mjs";
import {Tracks,shot} from "./tracks.mjs";
import {History,emptyPlan,layout,clone,id,nodeClip,validate,clamp,precise,defaultFx,defaultMaster,
    timeCode,title,displayGeom,divide,rangeEdit,soundAt,frames} from "./model.mjs";

const isField=e=>/^(INPUT|SELECT|TEXTAREA)$/.test(e?.tagName);
const sourceLabel=s=>s.file.split("/").pop();
const clickDownload=(url,name)=>{
    const a=document.createElement("a");a.href=url;a.download=name;
    document.body.append(a);a.click();a.remove();
};
export async function openEditor({raw,api,connected,active,commit,closed,files}){
    const original=raw&&raw!=="{}"?JSON.parse(raw):emptyPlan();
    original.markers??=[];
    validate(original);
    const hist=new History(original);
    let p=hist.plan,m=layout(p),selected=p.clips[0]?.id,cursor=0,range=[null,null],tab="clip";
    let running=false,loop=false,snap=true,mute=false,raf=0,rafScrub=0,toastTimer=0,aborter=null;
    let finished=false,manualHeight=0,confirmResolve=null,relink=null,dropSource=null,isBusy=false;
    let clipboard=null,dubTarget=null;
    const cache=new Map(), cleanup=new AbortController();
    const holder=document.createElement("div");
    holder.className="dapao-timeline-editor";
    const root=holder.attachShadow({mode:"open"});
    const css=document.createElement("link");css.rel="stylesheet";css.href=new URL("./editor.css?v=1",import.meta.url).href;
    const loaded=new Promise((resolve,reject)=>{css.onload=resolve;css.onerror=()=>reject(Error("剪辑器样式加载失败，请刷新页面"));});
    const dlg=document.createElement("dialog");
    dlg.setAttribute("aria-label","大炮视频剪辑");dlg.innerHTML=shell();
    root.append(css,dlg);document.body.append(holder);
    try{await loaded;}catch(e){holder.remove();throw e;}
    const $=name=>root.getElementById(name);
    const one=sel=>dlg.querySelector(sel),all=sel=>[...dlg.querySelectorAll(sel)];
    const action=name=>one(`[data-act="${name}"]`);
    function notice(text,time=3200){
        clearTimeout(toastTimer);
        $("toast").textContent=text;$("toast").hidden=false;
        toastTimer=setTimeout(()=>$("toast").hidden=true,time);
    }
    function fail(e){if(!finished&&e.name!=="AbortError")notice(e.message||String(e),5800);}
    const safe=fn=>(...args)=>{try{const v=fn(...args);v?.catch?.(fail);return v;}catch(e){fail(e);}};
    const row=()=>m.list.find(r=>r.c.id===selected);
    const activeRow=()=>m.rows.find(r=>r.start<=Math.min(cursor,m.end-1)&&r.end>Math.min(cursor,m.end-1));
    const player=makePlayer($("screen"),api,cache,notice),tracks=new Tracks($,cache);
    function ask(body,buttons,wide=false){
        pause();
        $("shade").hidden=false;$("popup").classList.toggle("wide",wide);
        $("popup").innerHTML=body+'<div class="action-row">'+buttons.map(([act,label,style])=>btn("ask-"+act,null,label,"",style||"secondary")).join("")+"</div>";
        ($("popup").querySelector("input")||$("popup").querySelector("button"))?.focus();
        return new Promise(resolve=>confirmResolve=resolve);
    }
    function answer(a){
        const field=$("popup").querySelector("input,select");
        $("shade").hidden=true;
        const done=confirmResolve;confirmResolve=null;done?.([a,field?.value]);dlg.focus({preventScroll:true});
    }
    async function busy(message,job){
        if(isBusy)return;
        pause();isBusy=true;$("busy").hidden=false;aborter=new AbortController();
        const label=s=>one("#busy strong").textContent=s;label(message);
        try{return await job(aborter.signal,label);}
        finally{$("busy").hidden=true;isBusy=false;aborter=null;}
    }
    function state(){
        const r=row(),has=m.end>0,sound=r?.lane==="sounds",zone=range[0]!=null||range[1]!=null;
        for(const [key,enabled] of Object.entries({
            undo:hist.past.length,redo:hist.future.length,play:has,prev:has,next:has,split:has,remove:r,copy:r,
            scenes:r&&!sound,keep:zone,ripple:zone,clear:zone,mark:has,in:has,out:has,apply:has,export:has,
            resetFx:r||tab==="canvas",muteV:has,muteA:m.sounds.length
        }))action(key).disabled=!enabled;
        for(const [name,val] of [["muteV",p.master.muteVideo],["muteA",p.master.muteAudio],["listen",mute]]){
            action(name).innerHTML=icon(val?"mute":"sound");
            action(name).classList.toggle("on",val);
        }
        action("snap").classList.toggle("on",snap);action("loop").classList.toggle("on",loop);
        $("status").textContent=`${m.rows.length} 段视频　${m.sounds.length} 段音频　${m.end} 帧　${+(m.end/m.fps).toFixed(3)} 秒`+
            (m.extent>m.end&&m.sounds.length?"　音频超出主轨的部分会截断":"");
        $("range").textContent=zone?`选区　${timeCode(range[0]??0,m.fps)} – ${timeCode(range[1]??m.end,m.fps)}`:"";
        $("summary").textContent=`${m.w} × ${m.h}　${+m.fps.toFixed(3)} fps　·　${(m.end/m.fps).toFixed(2)} 秒`;
        $("canvasInfo").textContent=p.master.ratio==="source"?"跟随原片":p.master.ratio;
        $("end").textContent=timeCode(m.end,m.fps);
        $("hero").hidden=has;$("screen").hidden=!has;
        $("count").textContent=p.sources.length;
    }
    function redrawInspector(reset=false){
        const sc=$("inspector"),top=sc.scrollTop,expanded=!!sc.querySelector("details[open]");
        sc.innerHTML=inspector(p,m,row(),tab);
        if(!reset&&expanded&&sc.querySelector("details"))sc.querySelector("details").open=true;
        sc.scrollTop=reset?0:top;
        action("clipTab").classList.toggle("selected",tab==="clip");
        action("canvasTab").classList.toggle("selected",tab==="canvas");
    }
    function drawBin(){
        const sc=$("bin"),top=sc.scrollTop;
        sc.innerHTML=library(p);sc.scrollTop=top;
        $("sourceActions").innerHTML=connected?btn("restore","reset","使用上游原片","清除剪辑并恢复上游直通","secondary"):"";
        paintBin();
    }
    function paintBin(){
        for(const el of all("article")){
            const s=p.sources[+el.dataset.index],item=cache.get(s.id);
            el.classList.toggle("active",row()?.c.src===s.id);
            el.classList.toggle("error",!!item?.error);
            if(item?.error)el.querySelector("small").textContent="请重新关联";
            el.querySelector(".thumb").classList.toggle("loading",s.video&&!item?.img&&!item?.error&&!item?.thumbDone);
            const ctx=el.querySelector("canvas").getContext("2d");
            if(s.video)shot(ctx,item,0,0,0,144,80);
        }
    }
    function resizeScreen(){
        const v=$("viewport"),screen=$("screen");
        const scale=Math.max(0,Math.min((v.clientWidth-12)/m.w,(v.clientHeight-12)/m.h));
        screen.style.width=m.w*scale+"px";screen.style.height=m.h*scale+"px";
    }
    function onResize(){
        const base=dlg.clientHeight, mobile=dlg.clientWidth<=730;
        const min=base<650?188:206;
        const h=clamp(manualHeight||Math.round(base*(mobile ? .32 : .342)),min,Math.max(min,base-(mobile?330:280)));
        dlg.style.setProperty("--timeline",h+"px");
        resizeScreen();tracks.resize();
    }
    function time(frame,scroll=false,force=false){
        cursor=clamp(Math.floor(frame),0,m.end);
        tracks.seek(cursor,scroll);
        $("clock").textContent=timeCode(cursor,m.fps);
        $("frameStat").textContent=cursor+" / "+m.end+" 帧";
        player.show(p,m,frame,running,force);
    }
    function pause(){
        cancelAnimationFrame(raf);
        if(running){running=false;player.pause();action("play").innerHTML=icon("play");time(cursor,false,true);}
    }
    function seek(frame,scroll=false){pause();time(Math.round(frame),scroll,true);}
    function play(){
        if(running){pause();return;}
        if(!m.end)return;
        player.enable();
        const a=loop?(range[0]??0):0,b=loop?(range[1]??m.end):m.end;
        if(b<=a)return;
        if(cursor>=b||cursor<a)cursor=a;
        let origin=cursor,last=performance.now(),waiting=0;
        running=true;action("play").innerHTML=icon("pause");
        time(cursor,true,true);
        const tick=now=>{
            if(!running||finished)return;
            const delta=(now-last)*.001;last=now;
            if(player.ready()&&waiting<1.5)waiting+=delta;
            else{origin+=delta*m.fps;waiting=0;}
            if(origin>=b){
                if(!loop){pause();time(b,true,true);return;}
                origin=a;
            }
            time(origin,true);raf=requestAnimationFrame(tick);
        };
        raf=requestAnimationFrame(tick);
    }
    function refresh({ins=true,bin=false,reset=false,scroll=false}={}){
        p=hist.plan;m=layout(p);cursor=clamp(cursor,0,m.end);
        if(!row())selected=activeRow()?.c.id||m.rows[0]?.c.id;
        if((range[0]??0)>=m.end||(range[1]??0)>m.end)range=[null,null];
        tracks.build(p,m,selected,cursor,range);
        if(bin)drawBin();else paintBin();
        if(ins)redrawInspector(reset);
        resizeScreen();state();time(cursor,scroll,true);
    }
    function change(fn,key="",options={}){
        pause();
        const d=clone(p),sel=selected,frame=cursor;
        try{fn(d);
            if(hist.commit(d,key))refresh(options);
        }catch(e){selected=sel;cursor=frame;refresh({bin:true});throw e;}
    }
    function pick(r,locate=false){
        if(!r)return;
        selected=r.c.id;tab="clip";
        if(locate&&(cursor<r.start||cursor>=r.end))seek(r.start);
        redrawInspector(true);state();paintBin();
        for(const [el,rec] of tracks.pieces)el.classList.toggle("sel",rec.c.id===selected);
    }
    async function preload(s){
        const old=cache.get(s.id);
        if(old?.key===s.key&&old?.file===s.file)return;
        const item={file:s.file,key:s.key};cache.set(s.id,item);
        try{
            const meta=await api.call("meta",s,cleanup.signal);
            if(finished||cache.get(s.id)!==item)return;
            if(s.key&&meta.key!==s.key&&s.id!=="@in")throw Error("文件已被替换");
            await Promise.allSettled(["strip","peaks"].filter(k=>k==="strip"?s.video:s.audio).map(async k=>{
                const data=await api.call(k,s,cleanup.signal);
                if(k==="strip"&&data.image){
                    item.img=new Image();item.img.src="data:image/jpeg;base64,"+data.image;await item.img.decode();
                    item.count=data.count;
                }else if(k==="peaks")item.peaks=data.peaks;
                if(!finished){paintBin();tracks.paint();}
            }));
            item.thumbDone=true;
            if(!finished)paintBin();
        }catch(e){
            if(!finished){item.error=true;paintBin();notice(title(s)+" 暂不可用，请点击素材上的「…」重新关联",6500);}
        }
    }
    function preloadAll(){for(const s of p.sources)preload(s);}
    async function addFiles(items){
        if(!items.length)return;
        const replace=relink,dub=dubTarget;relink=dubTarget=null;
        const existing=p.sources.length;
        if(existing+items.length>96&&!replace)throw Error("素材箱最多 96 项");
        const sources=[],problems=[];
        await busy("正在导入素材",async(signal,status)=>{
            for(const [i,item] of items.entries()){
                if(signal.aborted)break;
                try{
                    status(`正在导入 ${i+1}/${items.length} · ${item.name}`);
                    const file=await api.upload(item,signal);
                    const meta=await api.call("meta",file,signal);
                    sources.push({...file,id:id(),name:item.name,...meta});
                }catch(e){if(e.name!=="AbortError")problems.push(item.name+"："+e.message);}
            }
        });
        if(sources.length&&dub){
            const target=m.rows.find(t=>t.c.id===dub);
            if(!target)throw Error("选中的片段已改变，请重新选择");
            insertAudio(target,sources[0]);
            return;
        }
        if(sources.length&&replace)replaceSource(replace,sources[0]);
        else if(sources.length)change(d=>{
            for(const s of sources){
                d.sources.push(s);
                if(s.video){
                    cursor=layout(d).end;
                    const c=nodeClip(s);d.clips.push(c);selected=c.id;
                }else if(!d.sounds.length&&d.clips.length){
                    const c=soundAt(d,s,cursor,layout(d));selected=c.id;
                }
            }
        },"",{bin:true,reset:true,scroll:true});
        preloadAll();
        if(problems.length)notice(problems.join(" · "),7500);
        else if(!replace&&sources.length)notice("已导入 "+sources.length+" 项，视频已加入主轨");
    }
    function replaceSource(prev,s){
        const oldIdx=p.sources.findIndex(v=>v.id===prev.id);
        if(oldIdx<0)return;
        change(d=>{
            d.sources.splice(oldIdx,1,s);
            for(const c of d.clips.concat(d.sounds))if(c.src===prev.id){
                if(c.in>=s.duration)throw Error("新素材短于一个或多个片段的入点，未替换");
                c.src=s.id;c.out=Math.min(c.out,s.duration);
            }
        },"",{bin:true});
        preload(s);notice("已重新关联，超出素材的片尾自动收短");
    }
    function addSource(s,voice,frame=null){
        if(!s)return;
        change(d=>{
            if(voice){
                if(!s.audio)throw Error("这份素材没有音轨");
                const c=soundAt(d,s,frame??cursor,m);
                selected=c.id;cursor=Math.round(c.at*m.fps);
                if(cursor>=m.end&&m.end)throw Error("请将播放头移回主轨范围内的空白位置");
            }else{
                if(!s.video)throw Error("音频请拖到 A1 轨道");
                const i=frame==null?m.rows.length:m.rows.filter(r=>r.start+r.n/2<frame).length;
                const c=nodeClip(s);d.clips.splice(i,0,c);selected=c.id;cursor=layout(d).rows[i].start;
            }
            tab="clip";
        },"",{scroll:true});
    }

    function optionChange(input,live=false){
        const key=input.dataset.key||input.dataset.slider,r=row();
        let val=input.type==="checkbox"?input.checked:input.value;
        if(!["quality","fit","ratio"].includes(key)&&typeof val!=="boolean"){
            if(val===""||!Number.isFinite(+val))throw Error("请填写有效数字");
            val=+val;
            if(input.type!=="select-one"){
                if(val<+input.min||val>+input.max){refresh();throw Error(`可用范围 ${input.min} – ${input.max}`);}
                if(["zoom","x","y","volume"].includes(key))val/=100;
            }
        }
        if(tab==="clip"&&!r)return;
        change(d=>{
            if(tab==="canvas"){
                d.master[key]=val;
                const t=layout(d);
                if(t.fps!==m.fps){
                    cursor=Math.round(cursor*t.fps/m.fps);
                    d.markers=d.markers.map(x=>Math.round(x*t.fps/m.fps));
                    range=[null,null];
                }
            }else{
                const c=d[r.lane][r.i];c[key]=val;
                if(key==="at")d.sounds.sort((a,b)=>a.at-b.at);
                const t=layout(d),changed=t.list.find(a=>a.c.id===c.id);
                if(["speed","in","out","at"].includes(key)){
                    cursor=key==="out"?changed.end-1:changed.start;
                    c.fadeIn=Math.min(c.fadeIn,changed.n/t.fps);c.fadeOut=Math.min(c.fadeOut,changed.n/t.fps);
                }
            }
        },(selected||"project")+key,{ins:!live});
        if(live){
            const num=one(`[data-key="${key}"]`);
            if(num)num.value=input.value;
        }
    }
    function reorder(r,index){
        const i=clamp(index,0,m.rows.length-1);
        if(!r||r.lane!=="clips"||r.i===i)return;
        change(d=>{
            d.clips.splice(i,0,...d.clips.splice(r.i,1));
            cursor=layout(d).rows[i].start;
        },"",{scroll:true});
    }
    function cut(r,start,end){
        change(d=>{
            const obj=d[r.lane][r.i];
            const a=Math.max(0,start??obj.in),b=Math.min(r.source.duration,end??obj.out);
            if(b<=a)throw Error("至少保留一帧");
            if(r.lane==="sounds"&&start!=null)obj.at=precise(Math.max(0,(r.start+Math.round((a-obj.in)*m.fps/obj.speed))/m.fps));
            obj.in=precise(a);obj.out=precise(b);
            const t=layout(d),updated=t.list.find(v=>v.c.id===obj.id);
            cursor=start!=null?updated.start:updated.end-1;
            for(const k of ["fadeIn","fadeOut"])obj[k]=Math.min(obj[k],updated.n/t.fps);
        });
    }
    function insertAudio(r,source){
        const src=source||r.source;
        if(!src.audio)throw Error("所选素材没有可用的音轨");
        if(src.duration+.5/m.fps<r.c.out)throw Error("原声音频短于本段出点，请选择对应的完整素材");
        if(m.sounds.some(t=>t.start<r.end&&t.end>r.start))throw Error("A1 这个位置已有声音，请先移开或删除重叠片段");
        change(d=>{
            let track=d.sources.find(a=>a.key===src.key&&a.file===src.file);
            if(!track){d.sources.push(src);track=src;}
            const a={...nodeClip(track),in:r.c.in,out:Math.min(r.c.out,src.duration),at:precise(r.start/m.fps),
                speed:r.c.speed,volume:r.c.volume,fadeIn:r.c.fadeIn,fadeOut:r.c.fadeOut};
            d.sounds.push(a);d.sounds.sort((a,b)=>a.at-b.at);
            d.clips[r.i].mute=true;
            selected=a.id;cursor=r.start;tab="clip";
        },"",{bin:true,reset:true,scroll:true});
        preloadAll();
        notice((source?"已贴回原声":"已分离原声")+" · 本段声音已交给 A1 独立控制");
    }
    function menu(e,r){
        e.preventDefault();e.stopPropagation();pause();
        const v=r?.lane==="clips";
        if(r){
            // Anchor menu commands to the frame under the pointer on the chosen lane.
            pick(r);
            seek(clamp(tracks.at(e.clientX),r.start,r.end-1));
        }
        const items=[];
        const entry=(a,ic,name,k="")=>items.push([a,ic,name,k]);
        if(r){
            if(cursor>r.start&&cursor<r.end)entry("split","cut","在此分割","S");
            entry("copy","copy","复制一份","Ctrl D");
            if(v){
                if(r.source.audio)entry("detach","bars","分离原声");
                entry("dub","swap","贴回原声");
                entry("fullLength","reset","恢复原片长度");
            }
            if(r.source.audio)entry("mute",r.c.mute?"sound":"mute",r.c.mute?"恢复声音":"片段静音");
        }
        if(clipboard)entry("paste","plus","粘贴片段","Ctrl V");
        if(r)entry("remove","trash","删除","Delete");
        if(!items.length)return;
        const z=$("context"),box=dlg.getBoundingClientRect();
        z.innerHTML=items.map(([a,ic,name,k])=>'<button data-act="'+a+'" role="menuitem">'+icon(ic)+name+'<small>'+k+'</small></button>').join("");
        z.hidden=false;
        z.style.left=clamp(e.clientX-box.left,4,box.width-z.offsetWidth-5)+"px";
        z.style.top=clamp(e.clientY-box.top,4,box.height-z.offsetHeight-5)+"px";
    }
    function paste(){
        if(!clipboard)return;
        const {c,s,lane}=clipboard;
        change(d=>{
            const original=d.sources.find(x=>x.id===s.id);
            if(!original)d.sources.push(clone(s));
            if(original&&s.key!==original.key)throw Error("素材已更换，请重新复制");
            const piece={...c,id:id()};
            if(lane==="sounds"){
                piece.at=precise(cursor/m.fps);
                if(cursor>=m.end)throw Error("请先定位到主轨内的空白处");
                d.sounds.push(piece);d.sounds.sort((a,b)=>a.at-b.at);
            }else{
                const r=activeRow();
                let i=r?r.i:d.clips.length;
                if(r&&cursor>r.start&&cursor<r.end){divide(d,r,[cursor],m.fps);i++;}
                else if(r&&cursor>=r.end)i++;
                d.clips.splice(i,0,piece);
            }
            selected=piece.id;tab="clip";
        },"",{reset:true,bin:true,scroll:true});
        preloadAll();
    }
    async function doAction(key,el){
        $("context").hidden=true;
        if(key.startsWith("ask-")){answer(key.slice(4));return;}
        if(key==="abort"){aborter?.abort();return;}
        if(isBusy||confirmResolve)return;
        const r=row(),s=p.sources[Number(el?.closest("article")?.dataset.index)],v=activeRow();
        switch(key){
            case "import":relink=dubTarget=null;$("files").multiple=true;$("files").click();break;
            case "add":addSource(s,false);break;
            case "voice":addSource(s,true);break;
            case "mediaMore":{
                const used=m.list.some(t=>t.c.src===s.id);
                const options=[["cancel","取消"],["link","重新关联","primary"]];
                if(!used)options.splice(1,0,["remove","移出素材箱"]);
                const [res]=await ask(`<h2>管理素材</h2><p>${esc(title(s))}</p><p>${used?"重新关联会替换所有使用它的片段，保留剪辑参数。":"移出素材箱不会删除本地文件。"}</p>`,options);
                if(res==="remove")change(d=>{d.sources=d.sources.filter(t=>t.id!==s.id);},"",{bin:true});
                if(res==="link"){dubTarget=null;relink=s;$("files").multiple=false;$("files").click();}
                break;
            }
            case "clipTab":case "canvasTab":tab=key==="clipTab"?"clip":"canvas";redrawInspector(true);state();break;
            case "resetFx":
                change(d=>{
                    if(tab==="canvas")d.master=defaultMaster();
                    else if(r)Object.assign(d[r.lane][r.i],defaultFx());
                });break;
            case "focus":if(r)seek(r.start,true);break;
            case "detach":if(r?.lane==="clips")insertAudio(r);break;
            case "dub":
                if(r?.lane==="clips"){
                    dubTarget=r.c.id;relink=null;$("files").multiple=false;$("files").click();
                }break;
            case "fullLength":
                if(r?.lane==="clips")change(d=>{const c=d.clips[r.i];c.in=0;c.out=r.source.duration;cursor=r.start;});
                break;
            case "stash":case "cutclip":
                if(r){
                    clipboard={s:clone(r.source),c:clone(r.c),lane:r.lane};
                    if(key==="cutclip")await doAction("remove");
                    notice("片段已复制，定位后按 Ctrl V 粘贴",1400);
                }break;
            case "paste":paste();break;
            case "undo":case "redo":
                pause();if(hist.step(key==="redo")){range=[null,null];refresh({bin:true});preloadAll();}break;
            case "prev":case "next":seek(cursor+(key==="prev"?-1:1),true);break;
            case "play":play();break;
            case "loop":loop=!loop;state();break;
            case "listen":mute=!mute;player.mute(mute);state();break;
            case "full":dlg.classList.toggle("theater");resizeScreen();break;
            case "snap":snap=!snap;state();notice(snap?"吸附已开启":"吸附已关闭",1200);break;
            case "mark":change(d=>{const f=d.markers.indexOf(cursor);if(f<0)d.markers.push(cursor);else d.markers.splice(f,1);});break;
            case "more":case "less":case "fit":tracks.zoomTo(key==="fit"?0:tracks.zoom+(key==="more"?10:-10));break;
            case "split":{
                const t=r?.lane==="sounds"?r:v;
                if(t&&t.lane==="sounds"&&(cursor<=t.start||cursor>=t.end))throw Error("请把播放头移到选中的声音片段内部");
                if(t)change(d=>{selected=divide(d,t,[cursor],m.fps)[1].id;tab="clip";},"",{reset:true});
                break;
            }
            case "remove":
                if(r)change(d=>{d[r.lane].splice(r.i,1);selected=d[r.lane][r.i]?.id||d[r.lane][r.i-1]?.id;cursor=r.start;});
                break;
            case "copy":
                if(r)change(d=>{
                    const c={...r.c,id:id()};if(r.lane==="sounds")c.at=precise(r.end/m.fps);
                    d[r.lane].splice(r.i+1,0,c);cursor=r.end;selected=c.id;
                },"",{scroll:true});break;
            case "rotate":case "flip":case "mute":
                if(r)change(d=>{
                    const c=d[r.lane][r.i];if(key==="rotate")c.rotation=(c.rotation+90)%360;else c[key]=!c[key];
                });break;
            case "muteV":case "muteA":
                change(d=>{const k=key==="muteV"?"muteVideo":"muteAudio";d.master[k]=!d.master[k];});break;
            case "in":case "out":case "clear":
                if(key==="clear")range=[null,null];
                if(key==="in"){range[0]=Math.min(cursor,m.end-1);if(range[1]<=range[0])range[1]=null;}
                if(key==="out"){range[1]=Math.max(cursor,1);if(range[0]>=range[1])range[0]=null;}
                tracks.range=range;tracks.seek(cursor);state();break;
            case "keep":case "ripple":{
                const [a,b]=[range[0]??0,range[1]??m.end];
                change(d=>{rangeEdit(d,m,a,b,key==="keep");cursor=key==="keep"?0:a;selected=null;range=[null,null];});
                tracks.zoomTo(0);break;
            }
            case "scenes":{
                if(!r||r.lane!=="clips")return;
                const [res,strength]=await ask('<h2>自动分镜</h2><p>只分析所选片段，按画面变化寻找硬切。原片、片段顺序和配音不会改变。分割后可以撤销。</p><select aria-label="检测灵敏度"><option value="normal">标准 · 适合多数镜头</option><option value="high">灵敏 · 更多切点</option><option value="low">保守 · 减少误切</option></select>',[["cancel","取消"],["ok","开始检测","primary"]]);
                if(res!=="ok")return;
                const data=await busy("正在本地检测切点…",signal=>api.call("scenes",{...r.source,start:r.c.in,end:r.c.out,sensitivity:strength},signal));
                const points=data.times.map(t=>r.start+Math.round((t-r.c.in)*m.fps/r.c.speed)).filter(x=>x>r.start&&x<r.end);
                if(!points.length){notice("未检出明显切镜，可调高灵敏度或手动分割");return;}
                change(d=>{divide(d,r,points,m.fps);});
                notice("已分成 "+(points.length+1)+" 段，可按 Ctrl Z 撤销");break;
            }
            case "jump":{
                const [res,value]=await ask(`<h2>跳转到时间</h2><p>输入秒数或 时:分:秒:帧</p><input aria-label="跳转时间" type="text" value="${timeCode(cursor,m.fps)}">`,[["cancel","取消"],["ok","跳转","primary"]]);
                if(res==="ok"){
                    const t=value.trim().split(/[:：]/).map(Number),f=t.length===1?t[0]*m.fps:t.length===4?((t[0]*60+t[1])*60+t[2])*Math.round(m.fps)+t[3]:NaN;
                    if(!Number.isFinite(f))throw Error("时间格式无效");
                    seek(f,true);
                }break;
            }
            case "keys":await ask(shortcuts,[["ok","知道了","primary"]],true);break;
            case "restore":{
                const [res]=await ask("<h2>恢复上游直通？</h2><p>将清除当前工程的剪辑并关闭时间线。素材文件会保留。</p>",[["cancel","取消"],["ok","确认恢复","danger"]]);
                if(res==="ok"){commit("{}");dispose();}
                break;
            }
            case "export":case "apply":{
                validate(p,true);
                if(m.list.some(a=>cache.get(a.c.src)?.error))throw Error("有素材已失效，请先在素材箱重新关联");
                if(!connected && m.list.some(a=>a.c.src==="@in") && key==="apply")throw Error("上游原视频已断开，请先重新关联");
                if(key==="export"){
                    const out=await busy("正在本地导出 MP4…",signal=>api.call("export",{timeline:JSON.stringify(p)},signal));
                    clickDownload(api.url(out),"大炮剪辑_"+out.width+"x"+out.height+"_"+Date.now()+".mp4");
                    notice("已导出并开始下载，点击「应用剪辑」可继续接入工作流");
                }else{
                    commit(JSON.stringify(p));dispose();
                }break;
            }
            case "close":await close();break;
        }
    }
    async function close(){
        if(!$("context").hidden){$("context").hidden=true;return;}
        if(confirmResolve){answer("cancel");return;}
        if(isBusy){aborter?.abort();return;}
        if(dlg.classList.contains("theater")){dlg.classList.remove("theater");return;}
        if(JSON.stringify(hist.plan)!==initial){
            const opts=[["cancel","继续编辑"],["drop","放弃更改","danger"]];
            if(p.clips.length)opts.push(["ok","应用剪辑","primary"]);
            const [res]=await ask("<h2>有尚未应用的剪辑</h2><p>应用后，请保存 ComfyUI 工作流以便下次继续编辑。</p>",opts);
            if(res==="cancel")return;
            if(res==="ok"){await doAction("apply");return;}
        }
        dispose();
    }


    function magnet(f,e,exclude=null){
        if(!snap||e.altKey)return f;
        const targets=[0,m.end,...p.markers,...range.filter(x=>x!=null),...m.list.filter(r=>r.c.id!==exclude).flatMap(r=>[r.start,r.end])];
        if(exclude)targets.push(cursor);
        const near=targets.sort((a,b)=>Math.abs(a-f)-Math.abs(b-f))[0];
        return Math.abs(near-f)*tracks.scale<=6?near:f;
    }
    function pointer(e,onMove,onEnd){
        const cap=e.currentTarget;
        cap.setPointerCapture?.(e.pointerId);
        const events=new AbortController(), opts={signal:events.signal};
        const end=safe(ev=>{
            events.abort();
            if(cap.hasPointerCapture?.(e.pointerId))cap.releasePointerCapture(e.pointerId);
            cancelAnimationFrame(rafScrub);tracks.indicator(null);
            onEnd(ev,ev.type==="pointercancel");
        });
        cap.addEventListener("pointermove",safe(onMove),opts);
        cap.addEventListener("pointerup",end,opts);cap.addEventListener("pointercancel",end,opts);
    }
    function railDown(e){
        if(e.button!==0||isBusy||confirmResolve||!m.end)return;
        e.preventDefault();pause();
        const el=e.target.closest(".piece"),grip=e.target.dataset.grip,head=e.target.closest("#head");
        const frame=clamp(tracks.at(e.clientX),0,m.end);
        if(!el||head){
            const scrub=ev=>{
                const x=clamp(magnet(tracks.at(ev.clientX),ev),0,m.end);
                cancelAnimationFrame(rafScrub);rafScrub=requestAnimationFrame(()=>time(x));
            };
            if(!head)time(magnet(frame,e));
            pointer(e,scrub,(ev,cancel)=>{if(!cancel)seek(magnet(tracks.at(ev.clientX),ev));});
            return;
        }
        const r=(el.dataset.lane==="clips"?m.rows:m.sounds)[+el.dataset.pos];
        if(!r)return;
        pick(r);
        const sx=e.clientX,sc=tracks.sc.scrollLeft,source=r.source,main=r.lane==="clips";
        let dragged=false,delta=0,index=r.i,position=r.start,timeValue=null;
        const scrollEdge=ev=>{
            const box=tracks.sc.getBoundingClientRect();
            if(ev.clientX<box.left+14)tracks.sc.scrollLeft-=15;
            if(ev.clientX>box.right-14)tracks.sc.scrollLeft+=15;
        };
        pointer(e,ev=>{
            if(!dragged&&Math.abs(ev.clientX-sx)<3)return;
            dragged=true;scrollEdge(ev);
            const dx=ev.clientX-sx+tracks.sc.scrollLeft-sc;
            const shift=Math.round(dx/tracks.scale),speed=r.c.speed/m.fps;
            if(grip){
                const left=grip==="in";
                let lo=left?-Math.floor(r.c.in/speed+.000001):1-r.n;
                let hi=left?r.n-1:Math.floor((source.duration-r.c.out)/speed+.000001);
                if(!main){
                    if(left)lo=Math.max(lo,(m.sounds[r.i-1]?.end||0)-r.start);
                    else hi=Math.min(hi,(m.sounds[r.i+1]?.start??m.extent)-r.end);
                }
                const point=left?r.start:r.end;
                delta=clamp(magnet(point+shift,ev,r.c.id)-point,lo,hi);
                timeValue=clamp(r.c[grip]+delta*speed,0,source.duration);
                const newWidth=r.n+(left?-delta:delta);
                el.style.width=Math.max(1,tracks.scale*newWidth-1)+"px";
                el.style.left=tracks.pixel(r.start+(left?delta:0))+"px";
                tracks.indicator(point+delta);
                $("status").textContent=`${left?"原片入点":"原片出点"} ${timeValue.toFixed(3)} 秒　·　保留 ${(newWidth/m.fps).toFixed(3)} 秒`;
                // Scrub the source edge even when extending beyond the previous cut.
                if(main){
                    const c={...r.c,[grip]:timeValue};
                    const preview={...r,c,n:newWidth,start:0,end:newWidth};
                    player.show(p,{...m,rows:[preview],sounds:[],end:newWidth},left?0:newWidth-1,false,true);
                }
            }else if(main){
                el.classList.add("dragging");el.style.transform=`translateX(${dx}px)`;
                const f=tracks.at(ev.clientX);
                index=m.rows.filter(a=>a.i!==r.i&&a.start+a.n/2<f).length;
                const at=index===r.i?r.start:index<r.i?m.rows[index].start:m.rows[index].end;
                tracks.indicator(at);
                $("status").textContent="移动到第 "+(index+1)+" 段";
            }else{
                const start=magnet(r.start+shift,ev,r.c.id);
                position=clamp(start,m.sounds[r.i-1]?.end??0,(m.sounds[r.i+1]?.start??Math.max(m.end+r.n-1,r.end))-r.n);
                el.style.left=tracks.pixel(position)+"px";tracks.indicator(position);$("status").textContent="声音起点　"+timeCode(position,m.fps);
            }
        },(ev,cancel)=>{
            if(cancel){refresh();return;}
            if(!dragged){seek(clamp(frame,r.start,Math.max(r.start,r.end-1)));return;}
            if(grip&&delta)cut(r,grip==="in"?timeValue:null,grip==="out"?timeValue:null);
            else if(!grip&&main&&index!==r.i)reorder(r,index);
            else if(!grip&&!main&&position!==r.start)change(d=>{d.sounds[r.i].at=precise(position/m.fps);cursor=position;});
            else refresh();
        });
    }
    function panScreen(e){
        const r=activeRow();
        if(!r||e.button!==0)return;
        pause();pick(r);
        const g=displayGeom(r,m,p),dx=m.w-g.rw,dy=m.h-g.rh;
        const x=e.clientX,y=e.clientY,scale=$("screen").clientWidth/m.w;
        let changes=null;
        pointer(e,ev=>{
            if(Math.hypot(ev.clientX-x,ev.clientY-y)<4&&!changes)return;
            if(!dx&&!dy)return;
            const ox=dx?clamp(r.c.x+2*(ev.clientX-x)/scale/dx,-1,1):r.c.x;
            const oy=dy?clamp(r.c.y+2*(ev.clientY-y)/scale/dy,-1,1):r.c.y;
            changes={x:precise(ox),y:precise(oy)};
            const draft=clone(p);Object.assign(draft.clips[r.i],changes);player.show(draft,layout(draft),cursor);
        },(_,cancel)=>{
            if(changes&&!cancel)change(d=>Object.assign(d.clips[r.i],changes));
            else if(!cancel)play();else time(cursor);
        });
    }
    function keys(e){
        if(finished)return;
        const field=e.composedPath()[0];
        if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();safe(close)();return;}
        if(confirmResolve){
            if(e.key==="Enter"&&isField(field))answer("ok");
            return;
        }
        if(isBusy)return;
        if(isField(field)&&field.type!=="range"){
            if(e.key==="Enter"){e.preventDefault();field.blur();dlg.focus();}
            return;
        }
        if(e.key==="Tab")return;
        const ctrl=e.ctrlKey||e.metaKey,k=e.key.toLowerCase();
        const map=ctrl?{c:"stash",v:"paste",x:"cutclip",z:e.shiftKey?"redo":"undo",y:"redo",d:"copy",b:"split",enter:"apply"}:
            {" ":"play",s:"split",delete:"remove",backspace:"remove",i:"in",o:"out",m:"mark",n:"snap",f:"full",x:e.altKey?"clear":null,
             z:e.shiftKey?"fit":null,"=":"more","+":"more","-":"less","?":"keys"};
        const key=map[k];
        const local=["home","end","arrowleft","arrowright","arrowup","arrowdown","q","w"].includes(k);
        if(!key&&(ctrl||!local))return;
        e.preventDefault();e.stopImmediatePropagation();if(e.repeat&&!k.startsWith("arrow"))return;
        if(key){if(!action(key)?.disabled)safe(doAction)(key);return;}
        const r=row();
        if(k==="home"||k==="end")seek(k==="home"?0:m.end,true);
        if(k==="arrowleft"||k==="arrowright"){
            const direction=k==="arrowleft"?-1:1;
            if(e.altKey&&r?.lane==="clips")reorder(r,r.i+direction);
            else seek(cursor+direction*(e.shiftKey?Math.round(m.fps):1),true);
        }
        if(k==="arrowup"||k==="arrowdown"){
            const spots=Array.from(new Set([0,...m.rows.map(a=>a.start),...p.markers,m.end])).sort((a,b)=>a-b);
            seek(k==="arrowup"?spots.reverse().find(a=>a<cursor)??0:spots.find(a=>a>cursor)??m.end,true);
        }
        if(k==="q"||k==="w"){
            const a=activeRow();
            if(a&&cursor>a.start&&cursor<a.end){
                const pt=a.c.in+(cursor-a.start)*a.c.speed/m.fps;pick(a);
                cut(a,k==="q"?pt:null,k==="w"?pt:null);
            }
        }
    }
    dlg.addEventListener("click",safe(e=>{
        const a=e.target.closest("[data-act]");
        if(a&&!a.disabled)return doAction(a.dataset.act,a);
        if(e.target.closest("#drop"))safe(doAction)("import");
        if(e.target===$("shade"))answer("cancel");
    }));
    dlg.addEventListener("dblclick",safe(e=>{
        const el=e.target.closest("article");
        if(el&&!e.target.closest("button")){const s=p.sources[+el.dataset.index];addSource(s,!s.video);}
    }));
    dlg.addEventListener("dragstart",e=>{
        const el=e.target.closest("article");if(!el)return;
        dropSource=p.sources[+el.dataset.index];e.dataTransfer.setData("application/x-dapao-source",dropSource.id);
        e.dataTransfer.effectAllowed="copy";
    });
    dlg.addEventListener("dragend",()=>{dropSource=null;dlg.classList.remove("drag");tracks.indicator(null);});
    dlg.addEventListener("dragover",e=>{
        e.preventDefault();e.stopPropagation();
        if(!dropSource)dlg.classList.add("drag");
        if(dropSource&&e.target.closest("#rail"))tracks.indicator(clamp(tracks.at(e.clientX),0,m.end));
    });
    dlg.addEventListener("dragleave",e=>{if(!dlg.contains(e.relatedTarget))dlg.classList.remove("drag");});
    dlg.addEventListener("drop",safe(e=>{
        e.preventDefault();e.stopPropagation();dlg.classList.remove("drag");tracks.indicator(null);
        if(isBusy||confirmResolve)return;
        if(e.dataTransfer.files.length){relink=dubTarget=null;return addFiles([...e.dataTransfer.files]);}
        if(dropSource&&e.target.closest("#rail")){
            const src=dropSource;dropSource=null;
            addSource(src,!!e.target.closest("#audioTrack"),clamp(tracks.at(e.clientX),0,m.end));
        }
    }));
    $("files").addEventListener("change",safe(e=>{const f=[...e.target.files];e.target.value="";return addFiles(f);}));
    $("zoom").addEventListener("input",e=>tracks.zoomTo(+e.target.value));
    $("scroll").addEventListener("wheel",e=>{
        e.preventDefault();e.stopPropagation();
        if(e.ctrlKey||e.metaKey)tracks.zoomTo(tracks.zoom-Math.sign(e.deltaY)*6,e.clientX);
        else tracks.sc.scrollLeft+=e.deltaX||e.deltaY;
    },{passive:false});
    dlg.addEventListener("pointerdown",e=>{if(!e.target.closest("#context"))$("context").hidden=true;},true);
    $("rail").addEventListener("contextmenu",safe(e=>{
        const el=e.target.closest(".piece");
        const r=el?(el.dataset.lane==="clips"?m.rows:m.sounds)[+el.dataset.pos]:null;
        e.preventDefault();
        if(isBusy||confirmResolve)return;
        if(!r)seek(tracks.at(e.clientX));
        menu(e,r);
    }));
    $("rail").addEventListener("pointerdown",safe(railDown));
    $("screen").addEventListener("pointerdown",safe(panScreen));
    one(".resize").addEventListener("pointerdown",e=>{
        const h=one(".timeline").clientHeight;
        pointer(e,ev=>{manualHeight=h+e.clientY-ev.clientY;onResize();},()=>onResize());
    });
    $("inspector").addEventListener("input",safe(e=>{if(e.target.dataset.slider)optionChange(e.target,true);}));
    $("inspector").addEventListener("change",safe(e=>{
        if(e.target.dataset.key)optionChange(e.target);
        else if(e.target.dataset.slider)redrawInspector();
    }));
    dlg.addEventListener("cancel",e=>{e.preventDefault();safe(close)();});
    dlg.addEventListener("keydown",e=>e.stopPropagation());
    dlg.addEventListener("keyup",e=>e.stopPropagation());
    window.addEventListener("keydown",safe(keys),{capture:true,signal:cleanup.signal});
    const observer=new ResizeObserver(onResize);
    function dispose(){
        if(finished)return;
        finished=true;observer.disconnect();cleanup.abort();aborter?.abort();
        cancelAnimationFrame(rafScrub);cancelAnimationFrame(raf);clearTimeout(toastTimer);
        player.dispose();cache.clear();dlg.close();holder.remove();closed?.();
    }
    let initial=JSON.stringify(p);
    dlg.showModal();
    observer.observe(dlg);observer.observe($("viewport"));
    refresh({bin:true});onResize();
    async function start(){
        if(files?.length&&!p.clips.length){
            // Importing on the node creates a clean edit, even when a demo LoadVideo is wired.
            await addFiles(files);return;
        }
        if(connected&&active){
            const prior=p.sources.find(s=>s.id==="@in");
            if(!p.clips.length||prior){
                try{
                    const meta=await busy("正在读取上游视频…",signal=>api.call("meta",active,signal));
                    if(finished)return;
                    const src={...active,...meta,id:"@in",name:sourceLabel(active)};
                    if(!prior){
                        const d=emptyPlan();d.sources.push(src);d.clips.push(nodeClip(src));
                        hist.plan=d;initial=JSON.stringify(d);selected=d.clips[0].id;refresh({bin:true});
                    }else if(prior.file!==src.file||prior.key!==src.key){
                        const [what]=await ask("<h2>上游素材已更换</h2><p>使用新原片会重新开始剪辑。重新关联会尽量保留现有入点、出点和变速设置。</p>",
                            [["cancel","保留原工程"],["replace","重新关联"],["fresh","使用新原片","primary"]]);
                        if(what==="replace")replaceSource(prior,src);
                        if(what==="fresh")change(d=>{Object.assign(d,emptyPlan());d.sources=[src];d.clips=[nodeClip(src)];cursor=0;},"",{bin:true});
                        if(what==="cancel"){dispose();return;}
                    }
                }catch(e){if(e.name!=="AbortError")notice("上游视频暂不可用，可直接导入本地视频",5500);}
            }
        }else if(p.clips.length&&p.sources.some(s=>s.id==="@in")&&!connected){
            notice("上游已断开，请在素材箱通过「…」重新关联视频",6400);
        }else if(connected&&!p.clips.length)notice("先运行一次上游节点获取预览，或直接导入视频",4800);
        if(files?.length)await addFiles(files);
        preloadAll();
    }
    safe(start)();
    return dispose;
}
