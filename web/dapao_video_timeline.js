import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { openEditor } from "./timeline/editor.mjs?v=2";
import { layout,title } from "./timeline/model.mjs";
import { icon } from "./timeline/icons.mjs";

function fromRecord(rec){
    if(!rec?.filename)return null;
    return {type:rec.type||"input",file:[rec.subfolder,rec.filename].filter(Boolean).join("/").replaceAll("\\","/")};
}
const local={
    async call(action,body,signal){
        const res=await api.fetchApi("/dapao/timeline/"+action,{method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify(body),signal});
        const json=await res.json().catch(()=>({}));
        if(!res.ok)throw Error(json.error||"无法读取本地剪辑服务，请检查 ComfyUI 日志");
        return json;
    },
    url(item){
        const s=item?.file?item:fromRecord(item);
        if(!s?.file)return "";
        const parts=s.file.replaceAll("\\","/").split("/");
        const params={filename:parts.pop(),type:s.type||"input",subfolder:parts.join("/")};
        if(s.key)params.v=s.key;
        return api.apiURL("/view?"+new URLSearchParams(params));
    },
    async upload(file,signal){
        const data=new FormData();
        data.append("image",file,file.name);data.append("type","input");data.append("subfolder","dapao_timeline");
        const res=await api.fetchApi("/upload/image",{method:"POST",body:data,signal});
        if(res.status===413)throw Error("文件超过本机上传限制，可放入 ComfyUI/input 后使用「加载视频」接入");
        if(!res.ok)throw Error("上传失败，请检查格式和文件大小");
        const rec=await res.json();
        return fromRecord({...rec,filename:rec.name});
    }
};
const css=`:host{display:block;height:100%;min-height:0;color:#e5eaf2;overflow:hidden;background:#14181e;border-radius:7px;font:13px/1.45 "Microsoft YaHei UI","Segoe UI",sans-serif;box-sizing:border-box}
*{box-sizing:border-box} [hidden]{display:none!important}button{font:inherit;cursor:pointer;border:0;border-radius:6px;color:#c7d1e1;background:#2a303a;padding:0 11px;display:inline-flex;align-items:center;justify-content:center;gap:5px;white-space:nowrap;min-height:31px}
button:hover{filter:brightness(1.16)}
button:focus-visible{outline:2px solid #51d9c3}
section{height:100%;min-height:148px;padding:9px;display:grid;grid-template-rows:minmax(50px,1fr) 23px auto;gap:6px}
.hero{position:relative;overflow:hidden;display:flex;align-items:center;justify-content:center;background:#0c0e12;border-radius:5px;-webkit-user-select:none;user-select:none}
video{position:absolute;width:100%;height:100%;object-fit:contain}
.info{color:#b8c6d6;text-align:center;display:flex;align-items:center;gap:7px;flex-direction:column;font-size:12px}
.info svg{color:#65ddc4}
.tag{position:absolute;top:7px;left:7px;background:#0c1619d9;color:#86e4d2;border-radius:4px;padding:2px 7px;font-size:11px}
.line{display:flex;gap:2px;align-items:center;width:100%;overflow:hidden}
.strip{flex:1;display:flex;min-width:0;gap:2px;height:13px}
.strip i{border-radius:2px;background:#397996;box-shadow:inset 0 0 0 1px #80c8ef34}
.strip i:nth-child(even){background:#296a61}
small{font:11px Consolas,"Microsoft YaHei UI",monospace;color:#a8b6c8;padding-left:8px;white-space:nowrap}
.btm{display:flex;gap:6px}
.edit{flex:1;background:#54d9c0;color:#0c2a25;font-weight:600}.up,.download{width:34px;padding:0}
`;
let busy=false;
function build(node){
    const widget=node.widgets.find(w=>w.name==="timeline");
    if(!widget)return;
    widget.type="hidden";widget.computeSize=()=>[0,-4];
    if(widget.inputEl)widget.inputEl.style.display="none";
    const host=document.createElement("div");host.className="dapao-timeline-node";
    const root=host.attachShadow({mode:"open"});
    root.innerHTML=`<style>${css}</style><section>
    <div class="hero"><div class="info">${icon("clip",25)}<span>导入视频，或接入原生 VIDEO</span></div>
      <video preload="metadata" playsinline controls hidden></video><span class="tag" hidden></span></div>
    <div class="line"><div class="strip"></div><small>尚未剪辑</small></div>
    <div class="btm"><button class="edit">${icon("cut")}打开时间线剪辑</button><button class="up" title="导入视频或音频" aria-label="导入视频或音频">${icon("upload")}</button>
    <button class="download" title="下载本次成片" aria-label="下载本次成片" hidden>${icon("save")}</button></div>
    <input type="file" multiple accept="video/*,audio/*,.mkv,.mov,.webm,.avi,.ts,.flac,.m4a" hidden></section>`;
    const $=s=>root.querySelector(s),video=$("video");
    const dom=node.addDOMWidget("timeline_panel","dapao_timeline_panel",host,{serialize:false,hideOnZoom:false});
    dom.computeSize=width=>[width,Math.max(168,node.size[1]-186)];
    dom.options.getMinHeight=()=>166;
    node.setSize([Math.max(382,node.size[0]),Math.max(434,node.size[1])]);
    let last=null,dispose=null,prev="",removed=false,opening=false;
    function source(){
        const index=node.inputs?.findIndex(i=>i.name==="video");
        const parent=index>=0 && node.graph && node.inputs[index]?.link!=null ? node.getInputNode(index):null;
        if(!parent)return {connected:false,active:null};
        if(parent.type==="LoadVideo"){
            const file=parent.widgets?.find(w=>w.name==="file")?.value;
            if(file&&typeof file==="string")return {connected:true,active:{type:"input",file:file.replaceAll("\\","/"),bound:true}};
        }
        const rec=app.nodeOutputs?.[parent.id]?.timeline_result?.[0]||app.nodeOutputs?.[parent.id]?.images?.find(e=>/\.(mp4|webm|mov|mkv)$/i.test(e.filename));
        return {connected:true,active:fromRecord(rec||(last?.original?last:null))};
    }
    const read=()=>widget.value||"{}";
    function refresh(force=false){
        if(removed)return;
        const raw=read(),src=source(),key=raw+"|"+src.active?.file+"|"+src.connected;
        if(!force&&prev===key)return;
        if(prev&&key!==prev)last=null;
        prev=key;
        const strip=$(".strip");strip.replaceChildren();
        let p=null,m=null;
        try{if(raw!=="{}"){p=JSON.parse(raw);m=layout(p);}}catch{}
        const first=m?.rows[0];
        const rec=last?fromRecord(last):first?.source||src.active;
        const valid=!!rec?.file;
        $(".info").hidden=valid;video.hidden=!valid;$(".tag").hidden=!valid;
        $(".info span").textContent=src.connected?"运行一次上游以显示预览":"导入视频，或接入原生 VIDEO";
        $(".tag").textContent=last&&!last.original?"成片":m?"首段原片 · 运行后显示成片":"原片直通";
        $(".download").hidden=!last||last.original;
        $("small").textContent=m?`${m.rows.length} 段 · ${+(m.end/m.fps).toFixed(3)} 秒`:valid?"原片直通":"尚未剪辑";
        for(const r of m?.rows||[{n:1}]){
            const i=document.createElement("i");i.style.flex=String(r.n);
            if(!m)i.style.background=valid?"#2e6c60":"#323844";
            i.title=r.c?title(r.source):"";strip.append(i);
        }
        video.pause();video.onloadedmetadata=null;
        if(valid){
            video.onloadedmetadata=()=>{if(!last&&first)video.currentTime=first.c.in;};
            video.src=local.url(rec);video.load();
        }else{video.removeAttribute("src");video.load();}
    }
    function commit(raw){
        node.graph?.beforeChange?.(node);
        widget.value=raw;widget.callback?.(raw,app.canvas,node);
        last=null;refresh(true);
        node.graph?.afterChange?.(node);node.graph?.change?.();node.setDirtyCanvas?.(true,true);
    }
    async function open(files=[]){
        if(opening||busy||removed)return;
        video.pause();busy=opening=true;
        const closed=()=>{dispose=null;busy=opening=false;};
        try{
            dispose=await openEditor({raw:read(),api:local,...source(),files,commit,closed});
            if(removed)dispose?.();
        }catch(e){
            closed();app.extensionManager?.toast?.add({severity:"error",summary:"时间线剪辑",detail:e.message,life:6000});
            console.error("[DapaoVideoTimeline]",e);
        }
    }
    $(".edit").onclick=()=>open();
    $(".up").onclick=()=>$("input").click();
    $("input").onchange=e=>{const files=[...e.target.files];e.target.value="";if(files.length)open(files);};
    $(".download").onclick=()=>{if(last){const a=document.createElement("a");a.download="时间线剪辑.mp4";a.href=local.url(last);a.click();}};
    video.onerror=()=>{if(video.getAttribute("src")){video.hidden=true;$(".info").hidden=false;$(".info span").textContent="请打开剪辑器检查或生成兼容预览";}};
    host.ondragover=e=>{e.preventDefault();e.stopPropagation();};
    host.ondrop=e=>{e.preventDefault();e.stopPropagation();if(e.dataTransfer.files.length)open([...e.dataTransfer.files]);};
    for(const name of ["pointerdown","mousedown","dblclick","wheel"])host.addEventListener(name,e=>e.stopPropagation());
    node._timelineUpdate=msg=>{last=msg;refresh(true);};
    const timer=setInterval(()=>{if(node.graph&&!document.hidden)refresh();},650);
    node._timelineRemove=()=>{removed=true;clearInterval(timer);dispose?.();video.onerror=null;video.pause();video.removeAttribute("src");video.load();};
    requestAnimationFrame(()=>refresh());
}
app.registerExtension({
    name:"dapao.toolbox.videoTimeline",
    beforeRegisterNodeDef(Node,def){
        if(def.name!=="DapaoVideoTimeline")return;
        const created=Node.prototype.onNodeCreated,removed=Node.prototype.onRemoved,executed=Node.prototype.onExecuted;
        Node.prototype.onNodeCreated=function(){created?.apply(this,arguments);build(this);};
        Node.prototype.onRemoved=function(){this._timelineRemove?.();return removed?.apply(this,arguments);};
        Node.prototype.onExecuted=function(message){
            executed?.apply(this,arguments);
            if(message?.timeline_result?.[0])this._timelineUpdate?.(message.timeline_result[0]);
        };
    }
});
