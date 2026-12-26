import { app } from "../../scripts/app.js";

// Navigate the actual canvas. No changes to selection, queue, model or widget values.
const destinations = [
    ["提示词模型",601,"选择本地视觉模型、投影文件和推理参数"],
    ["优化节点",441,"查看优化技能、输出长度及参考素材输入"],
    ["Tela 底模",8,"选择 NVFP4 主模型、文本编码器和音视频 VAE"],
    ["INT8 底模",18,"选择 Tela INT8 分支模型"],
    ["原版模型",1388,"选择原版 H3 模型，下面是文本编码器和音视频 VAE"],
    ["后期模型",731,"选择 K6 成片放大模型"],
    ["Tela 采样",7,"首尾帧采样，下方为多模态采样"],
    ["原版采样",1422,"SelfLift、白模和固定音轨采样"],
    ["看成片",81,"24 fps 成片"],
];
let leave;
const buttonStyle = "border:1px solid #66888a;border-radius:6px;color:#e6f6f6;background:#19383e;font:600 14px/1.3 'Microsoft YaHei',sans-serif;cursor:pointer;min-width:0;white-space:nowrap;padding:4px 5px;";
function repaint(cv, scale, x, y) {
    cv.ds.scale = scale;
    cv.ds.offset[0] = x;
    cv.ds.offset[1] = y;
    cv.setDirty(true,true);
    cv.draw(true,true);
}
function jump(owner, id) {
    const cv = app.canvas;
    const graph = owner.graph;
    if (!cv?.ds || !graph || app.graph !== graph) return;
    const target = graph.getNodeById(id);
    if (!target) return;
    leave?.(false);
    const home = [cv.ds.scale,...cv.ds.offset];
    const view = cv.canvas.getBoundingClientRect();
    const [x,y] = target.pos;
    const [w,h] = target.size;
    const scale = Math.max(.25,Math.min(1.25,(view.width-200)/(w+175),(view.height-160)/(h+132)));
    repaint(cv,scale,view.width/(2*scale)-x-w/2,(view.height/2+24)/scale-y-h/2+16);
    const bar = document.createElement("div");
    bar.style.cssText = "position:fixed;z-index:1100;display:flex;gap:6px;padding:6px;background:#0c2026;border:1px solid #578f95;border-radius:10px;box-shadow:0 4px 16px #0006;transform:translateX(-50%);";
    bar.style.top = Math.max(view.top+18,92)+"px";
    bar.style.left = view.left + view.width/2+"px";
    function close(restore) {
        bar.remove();
        clearInterval(watch);
        if (leave===close) leave=undefined;
        if (restore && app.graph === graph) repaint(cv,...home);
    }
    const watch = setInterval(()=>{
        if (app.graph!==graph || graph.getNodeById(owner.id)!==owner || !cv.canvas.isConnected) close(false);
    },500);
    leave=close;
    for (const [caption, restore] of [["↩ 返回常用区",true],["留在这里",false]]) {
        const b=document.createElement("button");
        b.type="button"; b.textContent=caption;b.style.cssText=buttonStyle+"padding:7px 12px;";
        b.onclick=()=>close(restore);
        bar.append(b);
    }
    document.body.append(bar);
}

app.registerExtension({
    name:"Dapao.Tela.StudioNavigation",
    beforeConfigureGraph(){leave?.(false);},
    nodeCreated(node) {
        if(node.comfyClass!=="DapaoH3ExternalSeedPresets" || !node.addDOMWidget) return;
        const box=document.createElement("div");
        box.className="dapao-h3-nav";
        box.style.cssText="box-sizing:border-box;width:100%;padding:4px 10px 8px;display:grid;gap:5px;grid-template-columns:repeat(3,1fr);grid-template-rows:22px repeat(3,31px);";
        const title=document.createElement("div");
        title.style.cssText="grid-column:1/-1;color:#a9ded9;font:600 13px/22px 'Microsoft YaHei',sans-serif;";
        title.textContent="直达节点   ·   仅定位，不切换引擎";
        box.append(title);
        for(const [label,id,hint] of destinations) {
            const b=document.createElement("button");
            b.textContent=label; b.title="#"+id+"  "+hint;b.type="button";
            b.style.cssText=buttonStyle;
            b.onpointerdown=e=>e.stopPropagation();
            b.onpointerenter=()=>b.style.background="#28616a";
            b.onpointerleave=()=>b.style.background="#19383e";
            b.onclick=e=>{e.stopPropagation();jump(node,id);};
            box.append(b);
        }
        const widget=node.addDOMWidget("h3NodeNavigation","dapaoH3Navigation",box,{
            serialize:false,hideOnZoom:false,getHeight:()=>149,getMinHeight:()=>149,getMaxHeight:()=>149,
            surfaces:{canvas:"shown",vueNode:"shown",panel:"never"}
        });
        widget.serialize=false;
    }
});
