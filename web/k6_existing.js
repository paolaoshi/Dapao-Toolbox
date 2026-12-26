import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function notice(detail, severity = "info") {
    if (app.extensionManager?.toast?.add) {
        app.extensionManager.toast.add({severity, summary:"Kandinsky 6 成片放大", detail, life:6000});
    } else window.alert(detail);
}

function currentClip(node, inputs) {
    const manual = (inputs.saved_clip || "").trim();
    if (manual) return manual;
    const slot = inputs.interpolated || inputs.original;
    const owner = slot && node.graph.getNodeById(slot[0]);
    const preview = owner?.widgets?.find(w=>w.name==="videopreview")?.value?.params;
    const record = preview?.filename ? preview : app.nodeOutputs?.[slot?.[0]]?.gifs?.[0];
    if (!record?.filename || record.type!=="output" || !/\.mp4$/i.test(record.filename)) {
        const label = inputs.interpolated ? "补帧成片" : "普通成片";
        throw Error("没有找到"+label+"预览。请先出片，或填写 output 目录下的 MP4 文件名。");
    }
    return [record.subfolder,record.filename].filter(Boolean).join("/");
}

async function queueExisting(node) {
    if (node.mode !== 0) throw Error("请先打开「成片放大」开关。");
    const {workflow,output} = await app.graphToPrompt();
    const own = output[node.id];
    const saves = Object.entries(output).filter(([,n]) =>
        n.class_type==="SaveVideo" && String(n.inputs.video?.[0])===String(node.id));
    if (own?.class_type!=="DapaoK6VideoUpscale" || saves.length!==1)
        throw Error("请确认已开启放大组并连接一个保存视频节点。");
    const src = currentClip(node,own.inputs);
    const [saveId,saver] = saves[0];
    const inputs = {...own.inputs, saved_clip:src};
    delete inputs.original;
    delete inputs.interpolated;
    // Submit only this output and its three K6 loaders. Never traverse the H3 graph.
    const branch = {[node.id]:{...own,inputs},[saveId]:saver};
    for (const [port,expected] of Object.entries({
        sr_model:"UNETLoader", sr_vae:"Kandinsky6SRVAELoader",
        latent_upscaler:"Kandinsky6LatentUpscalerLoader"
    })) {
        const id=inputs[port]?.[0];
        if (output[id]?.class_type!==expected) throw Error("请使用画布中原配的三个放大模型加载器。");
        branch[id]=output[id];
    }
    const scale = branch[inputs.latent_upscaler[0]].inputs.target_scale;
    for(const n of Object.values(branch)) {
        if (Object.values(n.inputs).some(v=>Array.isArray(v) && !Object.hasOwn(branch,v[0])))
            throw Error("单独放大需要使用组内参数，请断开组外参数连线。");
    }
    if (!window.confirm("只放大已有成片？\n\n"+src+"\n倍率  "+scale+"\n\n本次不会重新生成原片，也不会再次补帧。")) return;
    const task=await api.queuePrompt(0,{workflow,output:branch});
    if(task?.error) throw Error(task.error.message || String(task.error));
    notice("已加入队列  "+scale+" · "+src, "success");
}
app.registerExtension({
    name:"dapao.toolbox.k6ExistingClip",
    nodeCreated(node) {
        if (node.comfyClass!=="DapaoK6VideoUpscale") return;
        let busy=false;
        const w=node.addWidget("button","只放大已有成片 · 不重跑 H3",null,async()=>{
            if(busy)return;
            busy=true;
            try{await queueExisting(node)}
            catch(e){notice(e.message||String(e),"error")}
            finally{busy=false}
        },{serialize:false});
        w.serialize=false;
    }
});
