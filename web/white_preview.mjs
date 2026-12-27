// This widget keeps thumbnails in memory. Only the selected frame number belongs to the recipe.
export const previewStyles=`
.palette{gap:8px;padding:12px}
.palette .rows{gap:5px;max-height:82px;overflow:auto}
.palette .row{padding:6px 9px}
.palette small{line-height:1.4}
#preview{display:grid;gap:6px}
#preview .meta{display:flex;align-items:center;gap:6px;justify-content:space-between}
#preview .meta small{color:#a8cdc6;font-size:12px}
#retry{font-size:12px;padding:2px 8px;min-height:24px;white-space:nowrap}
#proof{width:100%;height:166px;background:#0b1015;position:relative;overflow:hidden;cursor:zoom-in;padding:0;border:1px solid #293841}
#proof img{display:block;width:100%;height:100%;object-fit:contain}
#proof span{position:absolute;right:6px;bottom:5px;color:white;background:#12171cbd;padding:2px 6px;border-radius:4px;font-size:11px}
#previewMsg{line-height:1.35;font-size:12px}
#preview[data-state=warn] #previewMsg{color:#f3bd80}
`;
export const previewMarkup=`
<div id="preview" hidden>
  <div class="meta"><small id="previewTitle">分色预览</small><button id="retry">预览分色</button></div>
  <button id="proof" hidden aria-label="放大分色预览"><img alt="分色预览"><span>放大 ↗</span></button>
  <small role="status" id="previewMsg"></small>
</div>`;

function largeImage(url,caption,base){
    const host=document.createElement('div');host.className='dp-white-proof';document.body.append(host);
    const root=host.attachShadow({mode:"open"});
    root.innerHTML=`<style>dialog{padding:14px;border-radius:12px;background:#11191f;color:white;border:1px solid #394b55;max-width:92vw;max-height:93vh;font:14px/1.5 "Microsoft YaHei UI",sans-serif}
    dialog::backdrop{background:#060a0dd6}header{display:flex;align-items:center;gap:12px;margin-bottom:12px}
    b{flex:1}button{border:0;color:white;background:#284149;font:inherit;border-radius:5px;padding:6px 12px;cursor:pointer}
    img{display:block;object-fit:contain;width:min(82vw,1060px);height:min(78vh,840px);background:#090d10}</style>
    <dialog aria-label="分色预览大图"><header><b></b><button id="base">查看底图</button><button id="close">关闭</button></header><img alt="分色预览大图"></dialog>`;
    const dlg=root.querySelector("dialog"),img=root.querySelector("img"),compare=root.querySelector("#base");
    root.querySelector("b").textContent=caption;
    img.src=url;
    compare.hidden=!base;
    compare.onclick=()=>{const before=img.src===url;img.src=before?base:url;compare.textContent=before?"查看预览":"查看底图";};
    for(const key of ["keydown","wheel","pointerdown","mousedown","dblclick"])host.addEventListener(key,e=>e.stopPropagation());
    root.querySelector('#close').onclick=()=>dlg.close();
    dlg.onclose=()=>host.remove();
    dlg.showModal();
    return ()=>{dlg.close();host.remove();};
}

export function chooseFrame(items,current){
    const counts=new Map();
    for(const it of items){
        if(it.mode!=="point")continue;
        for(const a of it.anchors||[])counts.set(a.frame,(counts.get(a.frame)||0)+1);
    }
    if(!counts.size||counts.has(current))return current;
    return [...counts.keys()].sort((a,b)=>counts.get(b)-counts.get(a)||Math.abs(a-current)-Math.abs(b-current))[0];
}

function grab(media,ref,items,frame){
    const w=ref.image?media.naturalWidth:media.videoWidth,h=ref.image?media.naturalHeight:media.videoHeight;
    if(!w||!h)throw Error("请先载入定位画面。");
    const scale=Math.min(1,960/Math.max(w,h)),canvas=document.createElement("canvas");
    canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
    const ctx=canvas.getContext("2d");
    ctx.drawImage(media,0,0,canvas.width,canvas.height);
    const base=canvas.toDataURL("image/jpeg",.96);
    const rows=[];
    items.forEach((it,i)=>{
        if(it.mode==="auto"){rows.push({...it,anchors:[]});return;}
        const a=it.anchors.find(a=>a.frame===frame);
        if(!a)return;
        rows.push({...it,anchors:[{frame:0,points:a.points}]});
        const radius=Math.max(7,Math.round(Math.min(canvas.width,canvas.height)*.033));
        ctx.font="bold "+radius+"px sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";
        for(const [x,y,pos] of a.points){
            const px=x*canvas.width,py=y*canvas.height;
            ctx.beginPath();ctx.arc(px,py,radius,0,Math.PI*2);ctx.fillStyle=pos?it.color:"#293137";ctx.fill();
            ctx.lineWidth=2;ctx.strokeStyle='white';ctx.stroke();
            ctx.fillStyle='white';ctx.fillText(pos?String(i+1):"−",px,py+.5);
        }
    });
    return {base,marks:canvas.toDataURL("image/jpeg",.92),rows};
}

async function capture(ref,items,frame,signal,media){
    if(media&&(ref.image||(!media.seeking&&media.readyState>=2&&Math.floor((media.currentTime-ref.offset)*24)===frame))){
        return grab(media,ref,items,frame);
    }
    const target=ref.image?new Image():document.createElement("video");
    try{
        await new Promise((resolve,reject)=>{
            const done=err=>{clearTimeout(timer);signal.removeEventListener("abort",stop);err?reject(err):resolve();};
            const stop=()=>done(Error("已取消"));
            const timer=setTimeout(()=>done(Error("定位画面加载超时，请重新选帧。")),18000);
            signal.addEventListener("abort",stop,{once:true});
            target.onerror=()=>done(Error("未找到定位画面，请重新选帧。"));
            if(ref.image)target.onload=()=>done();
            else{
                target.muted=true;target.playsInline=true;target.preload="auto";
                target.onloadedmetadata=()=>{
                    const t=ref.offset+(frame+.15)/24;
                    if(t>=target.duration)return done(Error("定位帧已超出片段，请重新选帧。"));
                    target.currentTime=t;
                };
                target.onseeked=()=>done();
            }
            target.src=ref.url;
        });
        return grab(target,ref,items,frame);
    }finally{
        target.onerror=target.onload=target.onseeked=target.onloadedmetadata=null;
        target.removeAttribute("src");if(!ref.image)target.load();
    }
}

export function createPreview($,api,spec,refs){
    const root=$("#preview"),hint=$("#previewMsg"),title=$("#previewTitle"),retry=$("#retry"),proof=$("#proof"),image=$("#proof img");
    let controller=null,close=null,lastRef=null,base=null,recipe=null;
    const clear=()=>{
        controller?.abort();controller=null;close?.();close=null;
        image.removeAttribute("src");proof.hidden=true;base=null;
    };
    const state=(key,text,detail,button="")=>{
        root.dataset.state=key;title.textContent=text;hint.textContent=detail;
        retry.hidden=!button;if(button)retry.textContent=button;
    };
    const show=url=>{image.src=url;proof.hidden=false;};
    proof.onclick=()=>{close?.();close=largeImage(image.src,title.textContent,base);};
    function render(value){
        const s=JSON.stringify(value);
        if(s===recipe)return;
        clear();recipe=s;lastRef=null;
        root.hidden=!value.enabled;
        $("#how").hidden=!!value.enabled;
        if(value.enabled)state("idle","分色预览","应用后显示试色图。没有画面时请先运行一次。","预览分色");
    }
    async function preview(ref,media=null){
        const value=spec();
        if(!value.enabled)return;
        clear();lastRef=ref;root.hidden=false;
        if(!ref){state("idle","暂时没有画面","按类别的设置已保留。运行后这里显示成片实帧。","预览分色");return;}
        controller=new AbortController();
        const {signal}=controller;
        const frame=chooseFrame(value.items,value.previewFrame||0);
        const pos=ref.image?"首图":"第 "+(frame+1)+" 帧";
        const source=ref.label==="最近一次成片"?"白模":ref.image?"参考图":"原片";
        const caption=source+" · "+pos;
        state("loading","读取"+caption,"正在载入定位画面…");
        try{
            // Grab synchronously when possible, before the edit dialog releases its media element.
            const captureResult=await capture(ref,value.items,frame,signal,media);
            if(signal.aborted)return;
            const {marks,rows}=captureResult;base=captureResult.base;
            show(marks);
            state("pending","标记位置 · "+caption,"正在用 SAM 3.1 试色，仅处理这一帧…");
            if(!rows.length)throw Error("本帧没有有效标记，请在已标记帧应用。");
            const response=await api.fetchApi("/dapao/timeline/white-preview",{
                method:"POST",headers:{"Content-Type":"application/json"},signal,
                body:JSON.stringify({frame:base,palette:{enabled:true,items:rows,strength:value.strength}})
            });
            if(signal.aborted)return;
            const res=await response.json();
            if(signal.aborted)return;
            if(res.busy)throw Error("队列忙，先看定位图。空闲后点「重试」。");
            if(!response.ok||!res.preview?.startsWith("data:image/jpeg;base64,"))throw Error(res.error||"预览暂不可用，仍可运行分色。");
            const count=res.found.length,partial=count<value.items.length;
            if(count)show(res.preview);
            const message=partial?"本帧识别 "+count+" / "+value.items.length+" 项，其他帧的标记需运行后核对。":
                (source==="白模"?"试色只看当前帧，运行后检查整段跟踪。":"参考画面试色，实际轮廓以白模成片为准。");
            state(count?"ready":"warn",(count?"单帧试色":"标记位置")+" · "+caption,message,count?"":"重试");
        }catch(e){
            if(!signal.aborted)state("warn",(proof.hidden?"分色预览":"标记位置")+" · "+caption,e instanceof SyntaxError?"预览接口不可用，请刷新后重试。":e.message,"重试");
        }
    }
    retry.onclick=()=>preview(lastRef||refs()[0]);
    function executed(result){
        if(!result?.preview||!spec().enabled)return;
        clear();show(result.preview);root.hidden=false;
        state("final","成片实帧 · 第 "+(result.frame+1)+" 帧","点击放大。要看完整动作，请在白模成片中播放。");
    }
    return {render,preview,executed,clear};
}
