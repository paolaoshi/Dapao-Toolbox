import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { editPalette } from "./white_editor.mjs?v=move2";
import { createPreview, previewMarkup, previewStyles } from "./white_preview.mjs";

const style = `
:host{display:block;background:#12191f;border:1px solid #32434a;color:#e4edf1;border-radius:9px;height:100%;min-height:0;overflow:auto;font:14px/1.5 "Microsoft YaHei UI",sans-serif}
*{box-sizing:border-box}button,input,textarea{font:inherit;color:inherit}button{border:0;border-radius:6px;background:#263640;min-height:34px;cursor:pointer;padding:6px 10px}
button:hover{background:#3a4b57}button.on,.primary{background:#88dcce;color:#0d2c2c;font-weight:600}button.on:hover,.primary:hover{background:#a0eee0}
main{display:grid;gap:12px;padding:14px}header,nav,.row{display:flex;align-items:center;gap:8px}nav button{flex:1;padding:6px 2px;font-size:13px}
[hidden]{display:none!important}strong{font-size:16px}small{font-size:13px;line-height:1.65;color:#aec0cc}header{justify-content:space-between}
.strip{display:flex;gap:6px}.strip>*{flex:1;min-width:0}.slot{border:1px dashed #465d65;border-radius:7px;position:relative;overflow:hidden;height:74px;display:grid;place-items:center;color:#a5dddb}
.slot img{height:72px;width:100%;object-fit:contain}.remove{position:absolute;right:0;top:0;min-height:22px;padding:0 6px}
textarea{width:100%;padding:8px;background:#0c1116;border:1px solid #40525c;border-radius:5px;resize:vertical;min-height:58px;font-size:13px}
.rows{display:grid;gap:7px}.row{background:#1b2630;padding:8px 10px;border-radius:6px}.row span{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dot{width:15px;height:15px;border-radius:5px;border:1px solid #ffffff36}.dim{color:#93a8b5;font-size:12px}
.cap{color:#8dd6cb;font-size:13px}.err{color:#f3b982}.err:empty{display:none}
.source{padding:12px;gap:10px}.source section{display:grid;gap:7px}.source b{font-size:15px;color:#edf5f5}
.source nav button{white-space:nowrap;min-width:0}.source p{margin:0;font-size:13px;line-height:1.65;color:#d5e2e9}
.source em{font-weight:600;font-style:normal;color:#8cdacf;margin-right:8px}
.source .steps{gap:11px}.source .sample{padding:7px 10px;background:#202e37;border-left:2px solid #669d98;border-radius:3px}
.source label{color:#99e3d4;font-size:13px;font-weight:600}.source label span{margin-left:6px;color:#b7c9d4;font-size:12px;font-weight:400}
.source small{line-height:1.5}.source textarea{min-height:50px;padding:5px 8px;line-height:1.45}
.source .slot{height:64px;font-size:13px}.source .slot img{height:62px}
.source .slot:hover{border-color:#87d6ca}.source :focus-visible{outline:2px solid #87d6ca;outline-offset:1px}
`;
const modes=["视频转白模","图片转白模","文字转白模"];
const oldModes=[modes[0],"图片动起来","文字生成"];
const modeIndex=value=>modes.includes(value)?modes.indexOf(value):oldModes.indexOf(value);
const sourcePanel=`
<main class="source">
    <nav aria-label="白模视频生成方式"></nav>
    <section data-mode="0" class="steps" hidden>
        <b>在右侧「上传视频」换成原片，点「运行」</b>
        <p><em>直接转</em>「视频要求」留空，按原片构图和动作生成白模。</p>
        <p><em>想调整</em>在「视频要求」写要保留的细节，Qwen4 会结合画面优化。</p>
        <p><em>想剪辑</em>先在时间线点「应用剪辑」，再到「选段与自动分镜」设置起点和时长。</p>
        <small>完成后，在「同步对比」查看选段 A 和白模 B。</small>
    </section>
    <section data-mode="1" id="images" hidden>
        <b>上传 1–3 张图，生成一段白模视频</b>
        <small>首图定比例和构图，另两张补充参考。首帧会重绘成白模。</small>
        <div class="strip"></div>
        <input hidden type="file" multiple accept="image/png,image/jpeg,image/webp,image/bmp">
        <label for="motion">动作与运镜 <span>选填 · 留空时主体轻微运动，镜头缓慢推进</span></label>
        <textarea id="motion" rows="2" maxlength="3000" placeholder="例如，两人转身看向对方，镜头保持不动。"></textarea>
        <small>下方可调时长和长边。无需填「文字描述」或「视频要求」。</small>
    </section>
    <section data-mode="2" class="steps" hidden>
        <b>在下方「文字描述」写画面，点「运行」</b>
        <p><em>怎么写</em>交代谁在什么位置，先做什么、再做什么，镜头怎么动。</p>
        <p class="sample">全景固定。左边的人走到桌前，右边的人把杯子递给他。</p>
        <p><em>可选</em>打开「文字优化」，让 Qwen4 润色。关闭时使用原文。</p>
        <small>下方可调时长、比例和长边。无需上传视频或图片。</small>
    </section>
    <small role="status" class="err"></small>
</main>`;
const get=(node,name)=>node?.widgets?.find(w=>w.name===name);
const read=(s,fallback)=>{try{return JSON.parse(s)||fallback;}catch{return fallback;}};
function view(rec) {
    if(!rec?.filename)return "";
    const p=rec.filename.replaceAll("\\","/").split("/");
    return api.apiURL("/view?"+new URLSearchParams({filename:p.pop(),subfolder:[rec.subfolder,...p].filter(Boolean).join("/"),type:rec.type||"input"}));
}
function update(node,w,value){
    if(w.value===value)return;
    node.graph?.beforeChange?.(node);
    w.value=value;w.callback?.(value);
    node.graph?.afterChange?.(node);node.setDirtyCanvas(true,true);
}
function mount(node,source,options) {
    const fields=(source?["mode","files","motion"]:["palette"]).map(k=>get(node,k));
    if(fields.some(f=>!f))return;
    for(const w of fields){
        w.type="hidden";w.computeSize=()=>[0,-4];
        if(w.inputEl)w.inputEl.style.display="none";
    }
    const host=document.createElement("div");
    host.className=source?"dp-white-source":"dp-white-palette";
    const shadow=host.attachShadow({mode:"open"});
    const dom=node.addDOMWidget("white_panel","dapao_white_panel",host,{serialize:false,hideOnZoom:false});
    dom.computeSize=width=>[width,Math.max(190,node.size[1]-(source?188:66))];
    dom.options.getMinHeight=()=>192;
    node.setSize([Math.max(node.size[0],398),Math.max(node.size[1],source?510:400)]);
    const $=s=>shadow.querySelector(s);
    let render,dispose;
    if(source){
        const [mode,files,motion]=fields;
        // Match an older backend during a plugin update without displaying its old labels.
        const values=options?.includes?.(oldModes[1])&&!options.includes(modes[1])?oldModes:modes;
        shadow.innerHTML=`<style>${style}</style>${sourcePanel}`;
        node._whiteRestore=saved=>{
            const i=modeIndex(saved);
            if(i>=0)mode.value=values[i];
        };
        const upload=$("input"),status=$(".err");
        for(const value of modes){
            const b=document.createElement("button");b.textContent=value;
            b.onclick=()=>{status.textContent="";update(node,mode,values[modes.indexOf(value)]);render();};$("nav").append(b);
        }
        render=()=>{
            const i=modeIndex(mode.value);
            [...$("nav").children].forEach((b,k)=>{b.classList.toggle("on",i===k);b.setAttribute("aria-pressed",String(i===k));});
            shadow.querySelectorAll("[data-mode]").forEach(el=>{el.hidden=Number(el.dataset.mode)!==i;});
            if(i!==1)return;
            $("textarea").value=motion.value||"";
            const list=read(files.value,[]);$(".strip").replaceChildren();
            for(let j=0;j<3;j++){
                const slot = document.createElement(list[j]?"div":"button");slot.className="slot";$(".strip").append(slot);
                if(!list[j]){
                    slot.textContent=j===0?"＋ 上传首图":"＋ 参考图 "+(j+1);
                    slot.title=j===0?"点击或拖入图片，首图决定比例和构图":"选填，补充同一段视频里的主体和场景参考";
                    slot.onclick=()=>upload.click();continue;
                }
                const img = new Image();img.alt="图 "+(j+1);img.src=view({filename:list[j]});img.title=list[j];
                const x=document.createElement("button");x.className="remove";x.textContent="×";x.title="移除图 "+(j+1);
                x.onclick=()=>{update(node,files,JSON.stringify(list.filter((_,i)=>i!==j)));render();};
                slot.append(img,x);
            }
        };
        $("textarea").oninput=e=>update(node,motion,e.target.value);
        let busy=false;
        async function add(items){
            if(busy)return;
            const list=read(files.value,[]);
            if(items.length+list.length>3){status.textContent="最多三张，请先移除多余参考图。";return;}
            status.textContent="上传中…";busy=true;
            try{
                for(const file of items){
                    if(!/^image\/(png|jpe?g|webp|bmp)$/.test(file.type))throw Error("请选 PNG、JPG、WebP 或 BMP 图片。");
                    const data=new FormData();
                    data.append("image",file,file.name);data.append("type","input");data.append("subfolder","white_studio");
                    const res=await api.fetchApi("/upload/image",{method:"POST",body:data});
                    if(!res.ok)throw Error("上传失败，请检查图片和大小。");
                    const rec=await res.json();list.push([rec.subfolder,rec.name].filter(Boolean).join("/"));
                }
                update(node,files,JSON.stringify(list));status.textContent="";render();
            }catch(e){status.textContent=e.message;}finally{busy=false;}
        }
        upload.onchange=()=>{add([...upload.files]);upload.value="";};
        for(const event of ["dragover","drop"])host.addEventListener(event,e=>{
            if(modeIndex(mode.value)!==1)return;
            e.preventDefault();e.stopPropagation();if(event==="drop")add([...e.dataTransfer.files]);
        });
    }else{
        const [palette]=fields;
        shadow.innerHTML=`<style>${style}${previewStyles}</style><main class="palette"><header><strong>元素分色</strong><button id="power"></button></header>
            <small class="cap"></small><div class="rows"></div><button class="primary">打开分色面板</button>
            ${previewMarkup}<small id="how">先运行一次，再打开面板点选人物或道具。点击「应用分色」可先看单帧预览。也可以在运行前按类别和左右顺序指定颜色。</small><small class="err"></small></main>`;
        const spec=()=>read(palette.value,{});
        const preview=createPreview($,api,spec,()=>references());
        node._whiteClearProof=preview.clear;
        const apply=(value,ref,media)=>{
            update(node,palette,JSON.stringify(value));$(".err").textContent="";render();
            if(value.enabled)preview.preview(ref===undefined?references()[0]:ref,media);
        };
        render=()=>{
            const current=spec(),{enabled,items=[]}=current;
            preview.render(current);
            $("#power").textContent=enabled?"已开启":"已关闭";$("#power").classList.toggle("on",!!enabled);
            $(".cap").textContent=enabled?"已指定 "+items.length+" 个元素 · 运行后输出整段":"保持纯白 · 不加载分割模型";
            $(".rows").replaceChildren();
            for(const item of items){
                const row=document.createElement("div");row.className="row";
                row.innerHTML='<i class="dot"></i><span></span><div class="dim"></div>';
                row.firstElementChild.style.background=item.color;row.children[1].textContent=item.label;
                row.lastElementChild.textContent=item.mode==="auto"?item.query+" · 第 "+(Number(item.index)+1)+" 个":(item.anchors?.length||0)+" 帧标记";
                $(".rows").append(row);
            }
        };
        function references(){
            const graph=node.graph, nodes=graph._nodes, byType=t=>nodes.find(n=>n.type===t);
            const output=nodes.find(n=>n.type==="VHS_VideoCombine"&&n.getInputNode(0)===node);
            const cmp=nodes.find(n=>n.type==="DapaoVideoCompare"&&output&&n.getInputNode(1)===output);
            const last=cmp?.properties?.comparison?.last;
            const refs=[], add=(label,record,image=false,offset=0,limit=30)=>{
                const url=view(record);if(url&&!refs.some(s=>s.url===url))refs.push({label,url,image,offset,limit});
            };
            add("最近一次成片",app.nodeOutputs?.[output?.id]?.gifs?.[0]||get(output,"videopreview")?.value?.params||last?.[1]?.record);
            const source=byType("DapaoWhiteSource"), mode=get(source,"mode")?.value;
            if(mode===modes[0]){
                add("上次对比 A · 实际选段",last?.[0]?.record);
                const trim=byType("DapaoWhitePrevisClip"),tl=byType("DapaoVideoTimeline");
                const src=tl?.getInputNode(0)||byType("LoadVideo");
                const plan=read(get(tl,"timeline")?.value,{});
                if(!plan?.clips?.length)add("当前原片 · 选段", {filename:get(src,"file")?.value},false,Number(get(trim,"start")?.value||0),Number(get(trim,"max_seconds")?.value||30));
            }
            if(modeIndex(mode)===1)add("当前首图",{filename:read(get(source,"files")?.value,[])[0]},true);
            return refs;
        }
        const open=()=>{
            dispose?.();
            dispose=editPalette(spec(),references(),apply);
        };
        $("#power").onclick=()=>{const s=spec();if(!s.items?.length)return open();apply({...s,enabled:!s.enabled});};
        $(".primary").onclick=open;
        node._whiteStatus=(msg,frame)=>{
            $(".err").textContent=msg?.includes("补点")?msg:"";
            preview.executed(frame);
        };
    }
    for(const k of ["pointerdown","mousedown","click","dblclick","keydown","wheel"])host.addEventListener(k,e=>e.stopPropagation());
    node._whiteDispose=()=>{dispose?.();node._whiteClearProof?.();};
    node._whiteRefresh=render;requestAnimationFrame(render);
}
app.registerExtension({
    name:"dapao.toolbox.whiteStudio",
    beforeRegisterNodeDef(Node,def){
        if(!["DapaoWhiteSource","DapaoWhitePalette"].includes(def.name))return;
        const p=Node.prototype, old=p.onNodeCreated,config=p.onConfigure,remove=p.onRemoved,exec=p.onExecuted;
        p.onNodeCreated=function(){old?.apply(this,arguments);mount(this,def.name==="DapaoWhiteSource",def.input?.required?.mode?.[0]);};
        p.onConfigure=function(data){
            const saved=data?.widgets_values?.[0]??data?.widgets_values_named?.mode;
            config?.apply(this,arguments);
            this._whiteRestore?.(saved);
            this._whiteRefresh?.();
        };
        p.onRemoved=function(){this._whiteDispose?.();return remove?.apply(this,arguments);};
        p.onExecuted=function(msg){exec?.apply(this,arguments);this._whiteStatus?.(msg?.palette_status?.[0],msg?.palette_image?.[0]);};
    }
});
