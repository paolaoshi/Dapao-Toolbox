// Edits are source seconds. Program time and all user gestures live on the frame grid.
export const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
export const id=()=>globalThis.crypto?.randomUUID?.() || Date.now().toString(36)+Math.random().toString(36).slice(2);
export const clone=o=>JSON.parse(JSON.stringify(o));
export const ratios={"16:9":16/9,"9:16":9/16,"1:1":1,"4:3":4/3,"3:4":3/4,"21:9":21/9,"4:5":.8};
export const defaultMaster=()=>({ratio:"source",edge:0,fps:0,fit:"contain",quality:"normal",muteVideo:false,muteAudio:false});
export const emptyPlan=()=>({v:1,sources:[],clips:[],sounds:[],markers:[],master:defaultMaster()});
export const defaultFx=()=>({speed:1,volume:1,mute:false,fadeIn:0,fadeOut:0,fadePicture:true,fit:"default",rotation:0,flip:false,zoom:1,x:0,y:0});
export const nodeClip=(s,at=0)=>({id:id(),src:s.id,in:0,out:s.duration,at,...defaultFx()});
export const title=s=>s?.name || s?.file?.split("/").pop() || "未关联素材";
export const precise=n=>Number(Number(n).toFixed(8));
export function timeCode(frame,rate=24){
    const nominal=Math.round(rate)||24, f=Math.max(0,Math.round(frame));
    // Non-drop timecode. Always maps back to the exact frame number, including NTSC.
    return [Math.floor(f/nominal/3600),Math.floor(f/nominal/60)%60,Math.floor(f/nominal)%60,f%nominal]
        .map(n=>String(n).padStart(2,"0")).join(":");
}
export function durationTime(sec){
    return [Math.floor(sec/3600),Math.floor(sec/60)%60,Math.floor(sec)%60].slice(sec>=3600?0:1)
        .map(n=>String(n).padStart(2,"0")).join(":");
}
export const frames=(c,fps)=>Math.max(1,Math.round((c.out-c.in)*fps/c.speed));
const even=x=>Math.max(2,Math.round(x/2)*2);
function rate(value){
    for(const n of [24000,30000,60000,120000])if(Math.abs(value-n/1001)<.001)return n/1001;
    return value || 24;
}
export function layout(p){
    const byId=new Map(p.sources.map(s=>[s.id,s])), first=p.clips[0], src=byId.get(first?.src);
    const fps=rate(p.master.fps||src?.fps||24), rotated=first?.rotation%180===90;
    const sw=src?.width||1280,sh=src?.height||720,ratio=ratios[p.master.ratio]||(rotated?sh/sw:sw/sh);
    const edge=p.master.edge||Math.max(sw,sh);
    const w=even(ratio>=1?edge:edge*ratio), h=even(ratio>=1?edge/ratio:edge);
    const rows=[], sounds=[];
    let end=0;
    for(const lane of ["clips","sounds"]){
        p[lane].forEach((c,i)=>{
            const n=frames(c,fps), start=lane==="clips"?end:Math.round(c.at*fps);
            const row={lane,i,c,source:byId.get(c.src),start,n,end:start+n};
            if(lane==="clips"){end=row.end;rows.push(row);}else sounds.push(row);
        });
    }
    return {w,h,fps,rows,sounds,list:rows.concat(sounds),end,extent:Math.max(end,...sounds.map(r=>r.end),1),byId};
}
export function displayGeom(row,meta,p){
    const c=row.c, src=row.source, swap=c.rotation%180===90;
    const iw=swap?src.height:src.width,ih=swap?src.width:src.height;
    const fit=c.fit==="default"?p.master.fit:c.fit;
    const scale=(fit==="cover"?Math.max:Math.min)(meta.w/iw,meta.h/ih)*c.zoom;
    const rw=even(scale*iw),rh=even(scale*ih);
    const off=(a,b,pos)=>Math.sign(a-b)*Math.round(Math.abs(a-b)*(pos+1)/4)*2;
    const x=off(meta.w,rw,c.x),y=off(meta.h,rh,c.y);
    return {width:swap?rh:rw,height:swap?rw:rh,cx:x+rw/2,cy:y+rh/2,rw,rh};
}
export function validate(p,strict=false){
    if(!p || p.v!==1 || !Array.isArray(p.sources)||!Array.isArray(p.clips)||!Array.isArray(p.sounds)||!p.master)
        throw Error("工程数据无效，原剪辑保持不变");
    if(p.sources.length>96 || p.clips.length>256 || p.sounds.length>256)throw Error("每个工程最多 96 个素材，每条轨道最多 256 段");
    if(strict&&!p.clips.length)throw Error("请先向主轨添加视频");
    const ids=new Set();
    for(const s of p.sources){
        if(!s.id||ids.has(s.id)||!s.file||typeof s.file!=="string"||!Number.isFinite(s.duration)||s.duration<=0)throw Error("素材信息不完整");
        ids.add(s.id);
    }
    const m=layout(p);
    if(m.end/m.fps>14400)throw Error("成片请控制在 4 小时内");
    let prev=0;
    for(const r of m.list){
        const c=r.c,s=r.source;
        if(!s||!c.id||ids.has(c.id)||!Number.isFinite(c.in)||!Number.isFinite(c.out)||!Number.isFinite(c.speed)||c.speed<.25||c.speed>4||
            c.in<0 || c.in>=c.out || c.out>s.duration+.0001)throw Error("入点和出点需要在原片范围内，且入点早于出点");
        ids.add(c.id);
        if((r.lane==="clips"&&!s.video)||(r.lane==="sounds"&&!s.audio))throw Error("素材与轨道类型不匹配");
        if(r.lane==="sounds"){
            if(!Number.isFinite(c.at)||r.start<prev)throw Error("独立音轨已有片段，请先移到空白处");
            prev=r.end;
        }
    }
    return m;
}
export function subclip(r,from,to,fps,newId=true){
    const c=r.c,ans={...c,id:newId?id():c.id};
    if(from>r.start){ans.in=precise(c.in+(from-r.start)*c.speed/fps);ans.fadeIn=0;}
    if(to<r.end){ans.out=precise(c.in+(to-r.start)*c.speed/fps);ans.fadeOut=0;}
    if(r.lane==="sounds")ans.at=precise(from/fps);
    return ans;
}
export function divide(p,r,points,fps){
    const cuts=Array.from(new Set(points)).filter(t=>t>r.start&&t<r.end).sort((a,b)=>a-b);
    if(!cuts.length)throw Error("请把播放头移到片段内部");
    const ends=[...cuts,r.end];
    const clips=ends.map((b,i)=>subclip(r,i?ends[i-1]:r.start,b,fps,i>0));
    p[r.lane].splice(r.i,1,...clips);
    return clips;
}
export function rangeEdit(p,m,a,b,keep){
    if(!(b>a&&a>=0&&b<=m.end))throw Error("先设置有效的 I 入点和 O 出点");
    if(!keep && a===0 && b===m.end)throw Error("已选择整条时间线，请缩小选区");
    for(const key of ["clips","sounds"]){
        const rows=key==="clips"?m.rows:m.sounds;
        const pieces=[];
        for(const r of rows){
            const ranges=keep?[[a,b,a]]:[[0,a,0],[b,m.extent,b-a]];
            for(const [start,end,offset] of ranges){
                const x=Math.max(start,r.start),y=Math.min(end,r.end);
                if(y<=x)continue;
                const c=subclip(r,x,y,m.fps);
                if(key==="sounds")c.at=precise((x-offset)/m.fps);
                pieces.push(c);
            }
        }
        p[key]=pieces;
    }
    p.markers=p.markers.filter(k=>keep?(k>=a&&k<b):(k<a||k>=b)).map(k=>keep?k-a:k<a?k:k-b+a);
}
export function soundAt(p,s,frame,m){
    const next=nodeClip(s),last=m.sounds.find(r=>r.start>frame);
    const at=Math.max(frame,0,...m.sounds.filter(r=>r.start<=frame).map(r=>r.end));
    const cap=Math.min(last?.start??Infinity,m.end>at?m.end:Infinity);
    if(cap<=at)throw Error("独立音轨没有空位，请移动播放头");
    next.at=precise(at/m.fps);
    next.out=Math.min(s.duration,precise((cap-at)/m.fps));
    if(!Number.isFinite(next.out))next.out=s.duration;
    p.sounds.push(next);
    p.sounds.sort((a,b)=>a.at-b.at);
    return next;
}
export class History {
    constructor(plan){this.plan=clone(plan);this.past=[];this.future=[];this.key="";this.at=0;}
    commit(next,key=""){
        validate(next);
        if(JSON.stringify(next)===JSON.stringify(this.plan))return false;
        if(!key||this.key!==key||Date.now()-this.at>600){
            this.past.push(this.plan);
            if(this.past.length>80)this.past.shift();
        }
        this.key=key;this.at=Date.now();this.plan=next;this.future=[];
        return true;
    }
    step(redo=false){
        const src=redo?this.future:this.past,dst=redo?this.past:this.future;
        if(!src.length)return false;
        dst.push(this.plan);this.plan=src.pop();this.key="";return true;
    }
}
