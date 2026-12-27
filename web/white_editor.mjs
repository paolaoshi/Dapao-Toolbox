import { chooseFrame } from "./white_preview.mjs";
// Visual marks live in final-frame coordinates, independent of display zoom or letterboxing.
const swatches=["#3987ef","#f35358","#30c795","#ffc357","#a07bf6","#f2924f","#39bed4","#ff85b7"];
const glossary={人物:"person",人偶:"mannequin",杯子:"cup",椅子:"chair",桌子:"table",沙发:"sofa",车:"car",球:"ball",箱子:"box",包:"bag",狗:"dog",猫:"cat",其他:""};
const css=`
*{box-sizing:border-box} [hidden]{display:none!important}
dialog{width:min(1180px,96vw);height:min(782px,94vh);padding:0;background:#121920;border:1px solid #36444d;color:#e9f0f4;border-radius:15px;font:14px/1.5 'Microsoft YaHei UI',sans-serif;box-shadow:0 25px 80px #0006;display:grid;grid-template-rows:auto 1fr auto;overflow:hidden}
dialog::backdrop{background:#050910c4}
header,footer,.line,nav{display:flex;align-items:center;gap:9px}header,footer{padding:14px 22px;background:#1c252e;justify-content:space-between}
header strong{font-size:18px}small{font-size:13px;color:#a6b9c5}b{font-weight:600}button,input,select{font:inherit;color:inherit;border:1px solid transparent;border-radius:6px;background:#2a3642;min-height:34px;padding:5px 10px;min-width:0}
button,select,input[type=range],input[type=color]{cursor:pointer}button:hover{background:#384a58}button.on{background:#244445;color:#a0ede2;border-color:#609890}button:disabled{opacity:.36;cursor:default}.go{background:#89e0cf;font-weight:600;color:#0e3030;padding-inline:24px}.go:hover{background:#a4f4e2}
main{min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 338px}aside{background:#182029;border-left:1px solid #33414b;padding:19px;overflow:auto}aside>*+*{margin-top:15px}
article{display:grid;min-width:0;min-height:0;grid-template-rows:auto minmax(150px,1fr) auto auto;gap:12px;padding:18px 20px;overflow:auto}
.line{justify-content:space-between}.line>*{max-width:100%}nav>*{flex:1}input,select{background:#10171d;border-color:#344551}input{accent-color:#7cd8c8}input[type=color]{min-width:48px;width:48px;padding:3px}input[type=range]{flex:1;padding:0}
.stage{position:relative;display:grid;place-items:center;overflow:hidden;background:#080c11;border-radius:8px;text-align:center}
.stage>*{grid-area:1/1}video,img,#markers{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}#markers{cursor:crosshair;touch-action:none;user-select:none}
#markers span{position:absolute;display:grid;place-items:center;transform:translate(-50%,-50%);border:2px solid #fff;border-radius:50%;height:24px;width:24px;color:white;text-shadow:0 1px 2px #000;box-shadow:0 1px 6px #0009;font-weight:bold;cursor:grab}
#markers span.active{z-index:1}
#markers span.selected{z-index:2;outline:2px solid #16252a;box-shadow:0 0 0 4px #9cf6ea;opacity:1}
#markers.dragging,#markers.dragging span{cursor:grabbing}
#markers.dragging span.selected{opacity:.65!important}
#pointList{display:flex;gap:5px;flex-wrap:wrap;align-items:center;max-height:95px;overflow:auto}
#pointList button{min-height:28px;padding:3px 8px;font-size:12px}
#pointList small{flex-basis:100%}
#drop:not(:disabled){color:#ffb5ac}
#tools{flex-wrap:wrap}#tools>div{flex-wrap:wrap;gap:6px}

#list{display:grid;gap:6px;max-height:166px;overflow:auto}#list button{display:flex;align-items:center;gap:10px;text-align:left}#list span{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
i{display:block;width:16px;height:16px;border-radius:50%}#colors{display:flex;justify-content:space-between;gap:4px}#colors button{min-height:26px;width:26px;border-radius:50%;padding:0}#colors .chosen{box-shadow:0 0 0 2px #182029,0 0 0 4px #9fc9cb}
hr{border:none;border-top:1px solid #2c3b47}#tips{display:block;color:#b2c3cd;line-height:1.75}#error{color:#ffcb8e}#marks{display:flex;gap:6px;flex-wrap:wrap}#marks button{font-size:12px;min-height:25px}#counter{font-variant-numeric:tabular-nums}#empty{padding:28px;color:#a9b9c5;max-width:390px;line-height:2}
@media(max-width:820px){main{grid-template-columns:1fr;overflow:auto}article{min-height:430px}aside{overflow:visible}dialog{height:96vh}.line{flex-wrap:wrap}}
`;
export function editPalette(data,refs,apply){
    const host=document.createElement("div");host.className="dp-white-editor";document.body.append(host);
    const root=host.attachShadow({mode:"open"});
    root.innerHTML=`<style>${css}</style>
    <dialog aria-label="白模元素分色"><header><strong>元素分色　<small>应用后先看单帧预览</small></strong><button id="close" aria-label="关闭">✕</button></header>
    <main><article>
    <div class="line"><select id="source" aria-label="定位画面"></select><small id="guide"></small></div>
    <div class="stage"><div id="empty"></div><video playsinline muted preload="auto" hidden></video><img alt="参考图" hidden><div id="markers"></div></div>
    <div class="line" id="timeline"><button id="prev" title="上一帧">‹</button><input id="time" aria-label="标记帧" type="range" min="0" step="1" value="0"><button id="next" title="下一帧">›</button><small id="counter"></small></div>
    <div id="tools" class="line"><div class="line"><button id="pos" class="on">＋ 选中</button><button id="neg">－ 排除</button></div>
    <div class="line"><button id="drop" title="点选编号后按 Delete，或直接右键点编号">删除此点</button><button id="undo" title="撤销当前对象本帧的上一步操作（Ctrl+Z）">撤销</button><button id="clear" title="只清除当前对象在这一帧的点">清除本帧</button></div></div>
    </article>
    <aside><div class="line"><b>分色对象</b><button id="add">＋ 加一个</button></div><div id="list"></div>
    <div class="line"><input aria-label="对象名称" maxlength="30" id="name" style="flex:1"><button id="remove" title="移除该对象在所有帧上的标记">移除对象</button></div>
    <nav><button id="point">画面点选</button><button id="auto">按类别</button></nav>
    <div class="line" id="which"><select id="category" aria-label="类别"></select><select id="index" aria-label="从左数"></select></div>
    <input id="query" placeholder="英文名称，如 bicycle" maxlength="64" style="width:100%">
    <small id="tips"></small><div id="pointList" hidden></div><div id="marks"></div><hr>
    <div class="line"><b>指定颜色</b><div class="line"><small id="hex"></small><input type="color" aria-label="自定颜色" id="color"></div></div><div id="colors"></div>
    <div class="line"><span>整体浓度</span><input aria-label="整体浓度" id="strength" type="range" min="10" max="100"><small id="percent"></small></div></aside></main>
    <footer><small id="error">换素材或剪辑后请更新点位。应用后在节点看预览，运行生成整段。</small><div class="line"><button id="cancel">取消</button><button id="save" class="go">应用分色</button></div></footer></dialog>`;
    const $=s=>root.querySelector(s),dlg=$("dialog"),src=$("#source"),v=$("video"),img=$("img"),slider=$("#time");
    const items=structuredClone(data.items||[]);
    let i=0,frame=0,positive=true,ready=false,ref,closed=false;
    const marks=$("#markers"),history=new WeakMap(),defaultHint=$("#error").textContent;
    let selected=null,drag=null;
    const current=()=>items[i],anchors=()=>current().anchors||=[],anchor=()=>anchors().find(x=>x.frame===frame);
    const button=(parent,text,click,cls="")=>{const b=document.createElement("button");b.textContent=text;b.onclick=click;b.className=cls;parent.append(b);return b;};
    function add(){
        const j=items.length;
        items.push({label:"元素 "+(j+1),mode:refs.length?"point":"auto",query:"person",index:Math.min(7,j),color:swatches[j],anchors:[]});
        i=j;
    }
    if(!items.length)add();
    function bounds(){
        const box=$("#markers").getBoundingClientRect();
        const w=ref?.image?img.naturalWidth:v.videoWidth,h=ref?.image?img.naturalHeight:v.videoHeight;
        if(!ready||!w||!h)return;
        const scale=Math.min(box.width/w,box.height/h);
        return {left:(box.width-scale*w)/2,top:(box.height-scale*h)/2,w:w*scale,h:h*scale,box};
    }
    function draw(){
        marks.replaceChildren();const r=bounds();
        if(!r)return;
        items.forEach((item,j)=>{
            if(item.mode==="auto")return;
            const points=item.anchors?.find(a=>a.frame===frame)?.points||[];
            points.forEach((p,k)=>{
                const [x,y,pos]=p===drag?.point?drag.next:p;
                const el=document.createElement("span");el.textContent=pos?String(j+1):"−";
                el.dataset.item=j;el.dataset.point=k;
                el.title=(j+1)+" 号 · "+item.label+" · "+(pos?"选中":"排除")+"点 "+(k+1)+"\n拖动调整位置，右键删除此点";
                if(j===i)el.className=p===selected?"selected":"active";
                Object.assign(el.style,{left:r.left+x*r.w+"px",top:r.top+y*r.h+"px",background:pos?item.color:"#262626",opacity:i===j?"1":".65"});
                marks.append(el);
            });
        });
    }
    function list(){
        $("#list").replaceChildren();
        items.forEach((it,j)=>{
            const b=button($("#list"),"",()=>{i=j;selected=null;positive=true;render();},i===j?"on":"");
            b.innerHTML="<i></i><span></span><small></small>";b.children[0].style.background=it.color;
            b.children[1].textContent=(j+1)+"　"+it.label;
            b.children[2].textContent=it.mode==="auto"?"按类别":it.anchors.length+" 帧";
        });
    }
    function go(n){
        cancelDrag();selected=null;
        frame=Math.max(0,Math.min(Number(slider.max)||0,n));slider.value=frame;
        if(!anchor()?.points.some(p=>p[2]))positive=true;
        $("#error").textContent=defaultHint;
        if(ready&&!ref.image)v.currentTime=Math.min(v.duration-.001,ref.offset+(frame+.15)/24);
        $("#counter").textContent=(frame/24).toFixed(2)+" 秒 · 第 "+(frame+1)+" 帧";
        $("#prev").disabled=!frame;$("#next").disabled=frame>=Number(slider.max);
        draw();tools();
    }
    function tools(){
        $("#marks").replaceChildren();
        if(current().mode==="point"){
            for(const x of anchors().slice().sort((a,b)=>a.frame-b.frame))
                button($("#marks"),"第 "+(x.frame+1)+" 帧",()=>go(x.frame),frame===x.frame?"on":"");
        }
        const row=$("#pointList"),points=anchor()?.points||[],last=undoList().at(-1);
        if(!points.includes(selected)||current().mode==="auto")selected=null;
        row.replaceChildren();row.hidden=!points.length||current().mode==="auto";
        if(!row.hidden){
            const tag=document.createElement("small");
            tag.textContent="本帧 "+(i+1)+" 号 · "+points.length+" 个点，重叠时在这里选";
            row.append(tag);
            points.forEach((p,k)=>button(row,(p[2]?"＋":"−")+(k+1),()=>{
                selected=p;draw();tools();dlg.focus({preventScroll:true});
            },p===selected?"on":"").title=(p[2]?"选中":"排除")+"点 "+(k+1));
        }
        $("#drop").disabled=selected===null;
        $("#clear").disabled=!points.length;
        $("#undo").disabled=!last;
        $("#undo").textContent=last?"撤销"+last.action:"撤销";
        $("#pos").classList.toggle("on",positive);$("#neg").classList.toggle("on",!positive);
    }
    function render(){
        list();const item=current(),auto=item.mode==="auto";
        $("#error").textContent=defaultHint;
        $("#name").value=item.label;$("#color").value=item.color;$("#hex").textContent=item.color.toUpperCase();
        $("#point").classList.toggle("on",!auto);$("#auto").classList.toggle("on",auto);
        $("#which").hidden=!auto;$("#category").value=Object.values(glossary).includes(item.query)?item.query:"";
        $("#query").hidden=!auto||!!$("#category").value;$("#query").value=item.query||"";
        $("#index").value=String(item.index);$("#tools").hidden=auto;
        $("#tips").textContent=auto?"每个镜头重新从左数。先选人物，再选第几个。换位或遮挡时可改用点选。":"同一人可在头、躯干、腿上补点。拖动编号可调整，右键或选中后按 Delete 删单点。排除点用来避开相邻物体。换镜后请重新标记。";
        $("#guide").textContent=auto?"无需标点 · 各镜自动识别":"点击加点 · 拖动编号移动 · 右键删点";
        $("#add").disabled=items.length>=8;$("#remove").disabled=items.length===1;
        [...$("#colors").children].forEach((b,k)=>b.classList.toggle("chosen",swatches[k]===item.color));
        draw();tools();
    }
    function load(){
        ready=false;ref=refs[src.selectedIndex];slider.max=0;go(0);
        $("#empty").hidden=false;$("#empty").textContent=ref?"正在加载定位画面…":"还没有白模画面。可先按类别分色，或先运行一次，再回来点选成片。";
        v.hidden=img.hidden=true;$("#timeline").hidden=!ref||!!ref.image;
        if(ref)(ref.image?img:v).src=ref.url;
    }
    function loaded(image){
        if(!ref||!!ref.image!==image)return;
        if(!image&&!(v.duration>ref.offset))return fail();
        ready=true;$("#empty").hidden=true;(image?img:v).hidden=false;
        slider.max=image?0:Math.max(0,Math.round(Math.min(ref.limit,v.duration-ref.offset)*24)-1);
        go(0);
    }
    function fail(){$("#empty").textContent="定位素材失效，或起点超过片尾。请先运行一次，再使用最近成片。";}
    img.onload=()=>loaded(true);v.onloadeddata=()=>loaded(false);v.onerror=img.onerror=fail;
    refs.forEach((r,k)=>src.add(new Option(r.label,k)));if(!refs.length){src.add(new Option("尚无定位画面"));src.disabled=true;}
    src.onchange=load;slider.oninput=()=>go(+slider.value);$("#prev").onclick=()=>go(frame-1);$("#next").onclick=()=>go(frame+1);
    for(const [name,value] of Object.entries(glossary))$("#category").add(new Option(name,value));
    for(let n=0;n<8;n++)$("#index").add(new Option("从左第 "+(n+1)+" 个",n));
    $("#category").onchange=e=>{current().query=e.target.value;current().index=items.slice(0,i).filter(it=>it.mode==="auto"&&it.query===current().query).length;render();};
    $("#query").oninput=e=>current().query=e.target.value;$("#index").onchange=e=>current().index=+e.target.value;
    for(const key of ["point","auto"])$("#"+key).onclick=()=>{selected=null;current().mode=key;render();};
    $("#name").oninput=e=>{current().label=e.target.value;list();};
    $("#color").oninput=e=>{current().color=e.target.value;render();};
    swatches.forEach(c=>{const b=button($("#colors"),"",()=>{current().color=c;render();});b.title=c;b.style.background=c;});
    $("#strength").value=Math.round((data.strength||1)*100);
    $("#strength").oninput=()=>$("#percent").textContent=$("#strength").value+"%";$("#strength").oninput();
    $("#add").onclick=()=>{add();positive=true;render();$("#list").lastChild.scrollIntoView({block:"nearest"});};
    $("#remove").onclick=()=>{items.splice(i,1);i=Math.max(0,i-1);render();};
    $("#pos").onclick=()=>{positive=true;tools();};$("#neg").onclick=()=>{positive=false;tools();};
    // History stays in this dialog. Restrict undo to this object and video frame.
    function undoList(){
        const item=current();
        if(!history.has(item))history.set(item,new Map());
        const frames=history.get(item);
        if(!frames.has(frame))frames.set(frame,[]);
        return frames.get(frame);
    }
    function remember(action){
        const stack=undoList(),points=anchor()?.points||[];
        stack.push({action,points:structuredClone(points),index:points.indexOf(selected)});
        if(stack.length>50)stack.shift();
    }
    function setPoints(points,index=-1){
        if(!points.length)current().anchors=anchors().filter(a=>a.frame!==frame);
        else if(anchor())anchor().points=points;
        else anchors().push({frame,points});
        selected=points[index]||null;
        if(!points.some(p=>p[2]))positive=true;
        render();
        if(points.length&&!points.some(p=>p[2]))$("#error").textContent="这帧只剩排除点，请补一个选中点或清除本帧。";
    }
    function deleteOne(){
        const pts=anchor()?.points||[];
        if(!pts.includes(selected))return;
        remember("删点");setPoints(pts.filter(p=>p!==selected));
    }
    $("#drop").onclick=deleteOne;
    $("#clear").onclick=()=>{if(anchor()){remember("清除");setPoints([]);}};
    $("#undo").onclick=()=>{
        const last=undoList().pop();
        if(last)setPoints(last.points,last.index);
    };
    function pick(el){
        const hit=el.closest("[data-point]");
        if(!hit)return false;
        const j=Number(hit.dataset.item);
        if(j!==i)positive=true;
        i=j;selected=anchor().points[Number(hit.dataset.point)];
        return true;
    }
    const coord=n=>+Math.max(0,Math.min(1,n)).toFixed(5);
    marks.onpointerdown=e=>{
        const r=bounds();
        if(!r||e.button!==0||!e.isPrimary||drag)return;
        e.preventDefault();
        dlg.focus({preventScroll:true});
        if(!e.shiftKey&&pick(e.target)){
            drag={id:e.pointerId,point:selected,next:selected,x:e.clientX,y:e.clientY};
            marks.setPointerCapture(e.pointerId);
            render();return;
        }
        if(current().mode!=="point")return;
        const x=(e.clientX-r.box.left-r.left)/r.w,y=(e.clientY-r.box.top-r.top)/r.h;
        if(x<0||x>1||y<0||y>1)return;
        const pts=anchor()?.points||[];
        if(!positive&&!pts.some(p=>p[2])){$("#error").textContent="先在这一帧添加一个选中点。";return;}
        remember("加点");
        setPoints([...pts,[coord(x),coord(y),positive?1:0]],pts.length);
    };
    marks.onpointermove=e=>{
        if(!drag||drag.id!==e.pointerId)return;
        const r=bounds();if(!r||!r.w||!r.h)return;
        const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
        if(drag.next===drag.point&&Math.hypot(dx,dy)<3)return;
        marks.classList.add("dragging");
        const [x,y,pos]=drag.point;
        drag.next=[coord(x+dx/r.w),coord(y+dy/r.h),pos];
        draw();
    };
    function cancelDrag(){
        if(!drag)return;
        const id=drag.id;
        drag=null;marks.classList.remove("dragging");
        if(marks.hasPointerCapture(id))marks.releasePointerCapture(id);
        draw();
    }
    marks.onpointerup=e=>{
        if(!drag||drag.id!==e.pointerId)return;
        marks.onpointermove(e);
        const {point,next}=drag;
        if((point[0]!==next[0]||point[1]!==next[1])&&anchor()?.points.includes(point)){
            remember("移动");point[0]=next[0];point[1]=next[1];
        }
        cancelDrag();tools();
    };
    marks.onpointercancel=marks.onlostpointercapture=e=>{if(e.pointerId===drag?.id)cancelDrag();};
    window.addEventListener("blur",cancelDrag);
    marks.oncontextmenu=e=>{
        e.preventDefault();e.stopPropagation();
        if(drag){cancelDrag();return;}
        if(pick(e.target)){dlg.focus({preventScroll:true});deleteOne();}
    };
    dlg.addEventListener("keydown",e=>{
        if(e.key==="Escape"&&drag){e.preventDefault();cancelDrag();return;}
        if(drag||e.isComposing||e.target.matches("input,select,textarea,[contenteditable]"))return;
        if((e.ctrlKey||e.metaKey)&&!e.shiftKey&&e.key.toLowerCase()==="z"){
            e.preventDefault();if(!e.repeat)$("#undo").click();
        }else if((e.key==="Delete"||e.key==="Backspace")&&selected){
            e.preventDefault();if(!e.repeat)deleteOne();
        }
    });
    const observer=new ResizeObserver(draw);observer.observe($("#markers"));
    function close(){
        if(closed)return;closed=true;cancelDrag();window.removeEventListener("blur",cancelDrag);observer.disconnect();v.onerror=img.onerror=null;v.pause();v.removeAttribute("src");v.load();dlg.close();host.remove();
    }
    $("#close").onclick=$("#cancel").onclick=close;dlg.oncancel=close;
    $("#save").onclick=()=>{
        const bad=items.findIndex(it=>it.mode==="point"?!it.anchors?.length||it.anchors.some(a=>!a.points.some(p=>p[2])):!it.query.trim());
        if(bad>=0){
            i=bad;selected=null;
            const invalid=current().anchors?.find(a=>!a.points.some(p=>p[2]));
            if(current().mode==="point"&&invalid)go(invalid.frame);
            positive=true;render();
            $("#error").textContent="「"+current().label+"」"+(current().mode==="auto"?"请填写类别。":invalid?"这帧只剩排除点，请补一个选中点或清除本帧。":"请点选目标，或移除不需要的对象。");
            return;
        }
        const previewFrame=chooseFrame(items,frame);
        const media=ready&&previewFrame===frame?(ref.image?img:v):null;
        apply({enabled:true,items,strength:+$("#strength").value/100,previewFrame},ref||null,media);close();
    };
    for(const name of ["keydown","pointerdown","dblclick","wheel"])host.addEventListener(name,e=>e.stopPropagation());
    dlg.showModal();load();render();return close;
}
