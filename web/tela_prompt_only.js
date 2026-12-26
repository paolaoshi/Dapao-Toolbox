import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// One-off, local preview. Only #602 and its approved dependencies may reach /prompt.
// No video output, sampler, LoRA, second-stage, or full workflow metadata is posted.
const shared = {
    "602":"PreviewAny",
    "630":"DapaoTelaControl", "740":"DapaoTelaSlotSwitches", "736":"布尔孤海",
    "585":"CR Text", "399":"PrimitiveFloat",
    ...Object.fromEntries([1,2,3,402,403,404,405,406].map(i=>[i,"LoadImage"])),
    ...Object.fromEntries([410,411,412,711].map(i=>[i,"LoadVideo"])),
    ...Object.fromEntries([413,414,415].map(i=>[i,"LoadAudio"])),
};
const added = new WeakSet();
const getNode = (graph, id) => graph?.getNodeById(id) ?? graph?.getNodeById(String(id));
const find = (n, name) => n?.widgets?.find(w => w.name === name);
const current = node => getNode(app.graph,740) === node;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function previewBranch(output) {
    // Accept one layout at a time. Never mix old subgraph and new top-level links.
    const prefix = output["602"]?.inputs?.source?.[0] === "650:442" ? "650:" : "";
    const select = prefix+"442", optimizer = prefix+"441", model = prefix+"601", media = prefix+"640";
    const allowed = {
        ...shared, [select]:"ComfySwitchNode", [optimizer]:"DapaoLocalH3Prompt",
        [model]:"DapaoLocalModelLoader", [media]:"DapaoTelaInputs",
    };
    if (prefix) allowed["750"] = "DapaoH3StudioControls";
    const prompt = {};
    function include(id) {
        if (Object.hasOwn(prompt,id)) return;
        const src = output[id];
        if (!Object.hasOwn(allowed,id) || src?.class_type !== allowed[id])
            throw Error("提示词上游包含未识别的节点 #" + id + "，已停止提交。");
        const inputs = {...src.inputs};
        prompt[id] = { class_type:src.class_type, inputs };
        for (const value of Object.values(inputs)) {
            if (!Array.isArray(value)) continue;
            if (value.length !== 2 || !Number.isInteger(value[1]))
                throw Error("请核对提示词上游 #" + id + " 的连线。");
            include(String(value[0]));
        }
    }
    include("602");
    function linked(id,port,source,slot=0) {
        const v = prompt[id]?.inputs[port];
        if (!Array.isArray(v) || String(v[0])!==source || v[1]!==slot)
            throw Error("请恢复 #" + id + " 的 " + port + " 连线。");
    }
    linked("602","source",select);
    linked(select,"switch",media,13);
    linked(select,"on_true",optimizer);
    linked(optimizer,"prompt",media,12);
    linked(optimizer,"model",model);
    linked(media,"创作要求","585");
    linked(media,"任务","630");
    linked("630","优化提示词","736");
    linked("630","已选槽位","740",3);
    if (typeof prompt["585"].inputs.text !== "string" || !prompt["585"].inputs.text.trim())
        throw Error("请在 03 区填写创作要求。");
    prompt["736"].inputs.开关 = true;
    if ("guhai_toggle_dom" in prompt["736"].inputs) prompt["736"].inputs.guhai_toggle_dom = "true";
    return prompt;
}

async function submitPreview(prompt) {
    // api.queuePrompt triggers rgthree's seed hook. This preview doesn't queue a video.
    const res = await api.fetchApi("/prompt", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({prompt,client_id:api.clientId,partial_execution_targets:["602"]})
    });
    const task = await res.json();
    if (!res.ok || task.error || !task.prompt_id) {
        const first = Object.values(task.node_errors || {})[0]?.errors?.[0];
        throw Error(first?.details || first?.message || task.error?.message || "提交失败，请检查本机队列。");
    }
    return task.prompt_id;
}

async function previewResult(id) {
    // Use the submitted job's history, never the last text left in the preview widget.
    const path = "/history/" + encodeURIComponent(id);
    const end = Date.now()+20*60*1000;
    let failures = 0;
    while (Date.now()<end) {
        await wait(1500);
        let record;
        try {
            const response = await api.fetchApi(path,{cache:"no-store",signal:AbortSignal.timeout(12000)});
            if (!response.ok) throw Error("读不到任务记录");
            record = (await response.json())[id];
            failures = 0;
        } catch {
            if (++failures >= 5) throw Error("与本机断开连接，请在队列检查任务 " + id);
            continue;
        }
        if (!record) continue;
        const status = record.status;
        const error = status?.messages?.find(([event])=>event==="execution_error" || event==="execution_interrupted");
        if (error || status?.status_str === "error")
            throw Error(error?.[1]?.exception_message || "提示词任务已中断或失败。");
        const raw = record.outputs?.["602"]?.text;
        const text = Array.isArray(raw) ? raw.join("\n") : raw;
        if (typeof text==="string" && text.trim()) return text;
        if (status?.completed || status?.status_str==="success")
            throw Error("本次未返回提示词，请检查 #602 预览。");
    }
    throw Error("等待超时，请先检查队列中的原任务 " + id);
}

function editor(node) {
    if (!current(node)) throw Error("请切回原工作流后再操作。");
    const input = getNode(node.graph,585), toggle = getNode(node.graph,736);
    const text = find(input,"text"), opt = find(toggle,"开关");
    if (!text || !opt || input.comfyClass!=="CR Text" || toggle.comfyClass!=="布尔孤海")
        throw Error("请检查 #585 创作要求和 #736 优化开关。");
    return {input,toggle,text,opt};
}

function setEditor(node, value, on) {
    const {input,toggle,text,opt} = editor(node);
    const graph = node.graph;
    graph.beforeChange?.();
    try {
        for (const [owner, widget, next] of [[input,text,value],[toggle,opt,on]]) {
            const old = widget.value;
            if (next===old) continue;
            widget.value = next;
            widget.callback?.(next,app.canvas,owner);
            owner.onWidgetChanged?.(widget.name,next,old,widget);
        }
        toggle._guhaiSyncUI?.();
        graph.incrementVersion?.();
        graph.setDirtyCanvas(true,true);
    } finally { graph.afterChange?.(); }
}

function attach(node) {
    if (!node || added.has(node) || node.comfyClass!=="DapaoTelaSlotSwitches" ||
        String(node.id)!=="740" || !node.addDOMWidget) return;
    added.add(node);
    const root = document.createElement("div");
    root.className = "dapao-tela-prompt-only";
    root.style.cssText = "display:grid;grid-template-columns:1.4fr 1fr 1fr;grid-template-rows:34px 20px;gap:5px;box-sizing:border-box;width:100%;padding:4px 0;font:14px/20px 'Microsoft YaHei',sans-serif;pointer-events:auto";
    const status = document.createElement("span");
    status.setAttribute("role","status");
    status.style.cssText = "grid-column:1/-1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap";
    function message(text, warn=false) {
        status.title = status.textContent = text;
        status.style.color = warn ? "#ffd49a" : "#c7ebdf";
    }
    function fail(e) {
        const detail = e?.message || String(e);
        message(detail,true);
        app.extensionManager?.toast?.add?.({summary:"仅优化提示词",detail,severity:"error",life:7500});
    }
    function button(parent,label,callback,primary=false) {
        const el = document.createElement("button");
        el.type="button";
        el.textContent=label;
        el.style.cssText="cursor:pointer;border:0;border-radius:7px;min-height:32px;padding:2px 5px;font:600 14px 'Microsoft YaHei',sans-serif;background:"+
            (primary?"#bcead9;color:#0c302e":"#355061;color:#edf7ff");
        el.addEventListener("click",async e=>{
            e.stopPropagation();
            try { await callback(); } catch (err) { fail(err); }
        });
        parent.append(el);
        return el;
    }
    for (const evt of ["pointerdown","mousedown","dblclick"]) root.addEventListener(evt,e=>e.stopPropagation());
    let busy=false, result=null, restore=null;
    function update() {
        for (const [b,disabled] of [[start,busy],[view,busy || !result],[undo,busy || !restore]]) {
            b.disabled=disabled;
            b.style.opacity=disabled?".55":"1";
            b.style.cursor=disabled?"default":"pointer";
        }
        start.textContent = busy ? "优化中…" : "仅优化提示词";
    }
    function openResult() {
        if (!result || !current(node)) return;
        const dialog = document.createElement("dialog");
        dialog.className="dapao-tela-prompt-result";
        dialog.style.cssText="width:min(720px,88vw);max-height:90vh;box-sizing:border-box;margin:auto;padding:22px;border-radius:14px;border:1px solid #4b6177;background:#172832;color:#eef7ff;font:15px/1.6 'Microsoft YaHei',sans-serif";
        const title = document.createElement("strong");
        title.textContent="优化结果 · 可调整文字后填入";
        const info = document.createElement("p");
        info.textContent="当前创作要求保持原样。填入后将关闭提示词优化，可在左侧撤回。";
        const area = document.createElement("textarea");
        area.style.cssText="display:block;box-sizing:border-box;padding:14px;width:100%;height:42vh;background:#0c1c27;color:#fff;font:15px/1.7 sans-serif;border:1px solid #48606e;border-radius:8px;resize:vertical";
        area.value=result.text;
        area.setAttribute("aria-label","优化后的提示词");
        const actions = document.createElement("div");
        actions.style.cssText="display:flex;gap:10px;justify-content:flex-end;margin-top:14px";
        dialog.append(title,info,area,actions);
        button(actions,"保留原文",()=>dialog.close());
        button(actions,"填入并关闭优化",()=>{
            if (!area.value.trim()) {info.textContent="请填写要使用的提示词。";area.focus();return;}
            const {text,opt}=editor(node);
            if (text.value!==result.original && text.value!==result.text &&
                !window.confirm("创作要求已修改。用这次结果替换现有文字吗？")) return;
            if (text.value !== area.value || opt.value) {
                const previous={original:text.value,on:opt.value,filled:area.value};
                setEditor(node,area.value,false);
                restore=previous;
            }
            message("已填入 03 区，提示词优化已关闭");
            update();
            dialog.close();
        },true);
        dialog.addEventListener("close",()=>dialog.remove(),{once:true});
        document.body.append(dialog);
        dialog.showModal();
    }
    const start=button(root,"仅优化提示词",async()=>{
        if (busy || !current(node)) return;
        busy=true;
        result=null;
        update();
        message("正在核对参考素材…");
        try {
            const {output} = await app.graphToPrompt();
            if (!current(node)) throw Error("画布已切换，本次未提交。");
            const prompt=previewBranch(output);
            const id=await submitPreview(prompt);
            message("等待本地模型 · 不生成视频");
            const text=await previewResult(id);
            result={text,original:prompt["585"].inputs.text};
            message("优化完成，可查看或填入");
            openResult();
        } finally { busy=false;update(); }
    },true);
    const view=button(root,"查看结果",openResult);
    const undo=button(root,"撤回填入",()=>{
        if (!restore) return;
        const {text}=editor(node);
        if (text.value!==restore.filled && !window.confirm("填入后又改过文字，仍要恢复之前的原文吗？")) return;
        setEditor(node,restore.original,restore.on);
        restore=null;
        message("已恢复填入前的原文和开关");
        update();
    });
    root.append(status);
    update();
    message("只预览文字，原文和开关保持不变");
    const w=node.addDOMWidget("telaPromptOnly","telaPromptOnly",root,{
        serialize:false, hideOnZoom:false, getHeight:()=>70,getMinHeight:()=>70,getMaxHeight:()=>70,
        surfaces:{canvas:"shown",vueNode:"shown",panel:"never"}
    });
    w.serialize=false;
}

app.registerExtension({
    name:"dapao.toolbox.telaPromptOnly",
    loadedGraphNode(node) { attach(node); },
    afterConfigureGraph() { attach(getNode(app.graph,740)); },
});
