import { app } from "../../scripts/app.js";

// The workflow remains executable without this guide. Only read our own inputs.
const views = new WeakMap();
const panel = "DapaoTelaSlotSwitches", controller = "DapaoTelaControl";
const value = (node, key) => node?.widgets?.find(w => w.name === key)?.value;
function render(node) {
    const el = views.get(node);
    if (!el || !node.graph) return;
    const control = node.graph._nodes?.find(n => n.comfyClass === controller &&
        n.inputs?.some((x,i) => x.name === "已选槽位" && n.getInputNode(i) === node));
    const mode = value(control, "生成模式"), sound = value(control, "声音方式");
    const indices = (name,n) => Array.from({length:n},(_,i)=>i+1).filter(i=>value(node,name+i));
    const images = indices("图",6), clips = indices("视频",3), audio = indices("音频",3);
    const automatic = mode?.startsWith("自动");
    const white = mode === "白模预演";
    const needsVoice = sound === "参考音色" || (sound?.startsWith("自动") && audio.length);
    const hasLocks = control && value(control,"参考锁帧") !== "不锁帧";
    const multi = mode === "多模态参考" || white || (automatic &&
        (images.length>1 || (images.length && images[0]!==1) || clips.length || needsVoice || hasLocks || sound === "保留视频 1 原声"));
    const fixed = sound === "固定音轨 1";
    const rows = [];
    let warn = false;
    if (!control) rows.push("请将已选槽位连接到生成模式");
    else if (!multi) {
        const active = automatic ? (images.length ? "首帧图生视频" : "文生视频") : mode;
        rows.push("当前 · " + active, "上方参考开关暂不参与生成",fixed ? "固定使用音频 1" : "选多模态或白模后生效");
    } else {
        const summary = (kind,ids,tag) => ids.length ?
            kind + ids.join("、") + "  →  " + tag + " 1" + (ids.length>1 ? "–" + ids.length : "") : kind + "未启用";
        rows.push(summary("图",images,"Picture"),summary("视频",white ? ["白模",...clips] : clips,"Video"),
            fixed ? "固定音轨 · 音频 1" : sound === "保留视频 1 原声" ? "保留原声 · 视频 " + (clips[0] ?? "未选") :
            needsVoice && audio.length ? summary("音频",audio,"Audio") : "生成新声音");
        const error = white && clips.length>2 ? "白模最多再配两段视频" :
            sound==="保留视频 1 原声" && (white || !clips.length) ? "保留原声需在多模态开启视频" :
            needsVoice && !audio.length ? "请开启音频或选择自动声音" :
            !images.length && !clips.length && !white && !hasLocks ? "请开启参考图、视频或锁帧" : "";
        if (error) { rows[2] = error; warn = true; }
    }
    el.style.color = warn ? "#ffc583" : "#c6f3e8";
    el.textContent = rows.join("\n");
}
function update(graph) {
    for (const n of graph?._nodes ?? []) if (views.has(n)) render(n);
}
app.registerExtension({
    name: "dapao.toolbox.telaSlotGuide",
    nodeCreated(node) {
        if (![panel,controller].includes(node.comfyClass)) return;
        for (const widget of node.widgets ?? []) {
            const cb = widget.callback;
            widget.callback = function(...args) {
                const result = cb?.apply(this,args);
                update(node.graph);
                return result;
            };
        }
        if (node.comfyClass !== panel || !node.addDOMWidget) return;
        const el = document.createElement("div");
        el.className = "dapao-tela-guide";
        el.style.cssText = "white-space:pre;box-sizing:border-box;width:100%;height:88px;pointer-events:none;padding:6px 12px;background:#0c2529;border-radius:9px;font:600 15px/24px 'Microsoft YaHei',sans-serif";
        const w = node.addDOMWidget("telaSlotGuide","telaGuide",el,{
            serialize:false,hideOnZoom:false,getHeight:()=>88,getMinHeight:()=>88,getMaxHeight:()=>88,
            surfaces:{canvas:"shown",vueNode:"shown",panel:"never"}
        });
        w.serialize = false;
        views.set(node,el);
    },
    afterConfigureGraph() { update(app.graph); },
    loadedGraphNode(node) { if(views.has(node)) requestAnimationFrame(()=>render(node)); }
});
