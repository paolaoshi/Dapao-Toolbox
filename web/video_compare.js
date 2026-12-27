import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { createPlayer } from "./video_compare_player.mjs?v=4";

const css = document.createElement("link");
css.rel="stylesheet";css.href=new URL("./video_compare.css", import.meta.url).href;document.head.append(css);

function fileRecord(params) {
    if (!params?.filename || !["input","output","temp"].includes(params.type)) return null;
    const parts=params.filename.replaceAll("\\","/").split("/");
    return {filename:parts.pop(), subfolder:[params.subfolder,...parts].filter(Boolean).join("/"), type:params.type};
}
const view = rec => rec ? api.apiURL("/view?" + new URLSearchParams(rec)) : "";

app.registerExtension({
    name:"dapao.toolbox.videoCompare",
    async beforeRegisterNodeDef(Node, def) {
        if(def.name!=="DapaoVideoCompare")return;
        const oldCreate=Node.prototype.onNodeCreated, oldRemove=Node.prototype.onRemoved,oldExecuted=Node.prototype.onExecuted, oldConfigure=Node.prototype.onConfigure;
        Node.prototype.onNodeCreated=function(){
            oldCreate?.apply(this,arguments);
            const node=this;
            const config=()=>node.properties.comparison??={mode:"split",position:50,angle:0,swapped:false,files:[null,null]};
            // Graph.configure replaces properties after the widget has been constructed.
            const state=new Proxy({}, {get:(_,key)=>config()[key],set:(_,key,value)=>{config()[key]=value;return true;}});
            const input=i=>node.graph && node.inputs?.[i]?.link != null ? node.getInputNode(i) : null;
            async function pick(i){
                if(input(i))return;
                const file=document.createElement("input");file.type="file";file.accept="video/*,.mkv,.avi,.mov,.m4v,.wmv,.mpg,.ts,.mts,.m2ts,.flv,.ogv,.3gp";
                file.onchange=async()=>{const item=file.files[0];if(!item)return;
                    const form=new FormData();form.append("image",item);form.append("type","input");form.append("subfolder","video_compare");
                    try{const res=await api.fetchApi("/upload/image",{method:"POST",body:form});if(!res.ok)throw Error("视频上传失败");
                        const result=await res.json();config().files[i]=fileRecord({filename:result.name,type:"input",subfolder:result.subfolder});refresh();}
                    catch(e){ui.root.querySelector(".status").textContent=e.message;}};
                file.click();
            }
            const proxies=new Map();
            let active=true;
            const ui=createPlayer(state,{connected:i=>!!input(i),pick,async fallback(record){
                const key=view(record);
                if(!key||proxies.has(key))return false;
                proxies.set(key,null);
                try{
                    const res=await api.fetchApi("/dapao/timeline/proxy",{method:"POST",headers:{"Content-Type":"application/json"},
                        body:JSON.stringify({type:record.type,file:[record.subfolder,record.filename].filter(Boolean).join("/")})});
                    if(!res.ok)return false;
                    const proxy=await res.json();
                    const converted=fileRecord({filename:proxy.file,type:proxy.type});
                    if(!converted)return false;
                    proxies.set(key,converted);proxies.set(view(converted),null);refresh();return true;
                }catch{return false;}
            },async exportPair(a,b,mode){
                const res=await api.fetchApi("/dapao/video-compare/export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({a,b,mode})});
                const result=await res.json();if(!res.ok)throw Error(result.error||"导出失败");
                const link=document.createElement("a");link.href=view(result);link.download="视频对比-"+(mode==="horizontal"?"左右":"上下")+".mp4";link.click();
            }});
            function refresh(){
                for(let i=0;i<2;i++){
                    const n=input(i),old=config().last?.[i];let rec=null;
                    if(input(2) && !active){ui.setMedia(i,null,"");continue;}
                    if(n){
                        const preview=n.widgets?.find(w=>w.name==="videopreview")?.value?.params;
                        if(["VHS_LoadVideo","VHS_LoadVideoFFmpeg","LoadVideo"].includes(n.type)){
                            const name=n.widgets?.find(w=>w.name==="video"||w.name==="file")?.value;
                            rec=typeof name==="string"&&name?fileRecord({type:"input",filename:name}):fileRecord(preview);
                        }else rec=(old?.id===String(n.id)?old.record:null) || fileRecord(preview);
                    }else rec=config().files?.[i];
                    rec=proxies.get(view(rec))||rec;ui.setMedia(i,rec||null,view(rec));
                }
            }
            const widget=node.addDOMWidget("comparison_player","video_compare",ui.root,{serialize:false,hideOnZoom:false});
            widget.computeSize=(width)=>[width,Math.max(300,node.size[1]-126)];
            widget.options.getMinHeight=()=>300;
            node.setSize([Math.max(node.size[0],590),Math.max(node.size[1],556)]);
            node._compareRefresh=refresh;
            node._compareResult=(records,enabled)=>{active=enabled!==false;config().last=records.map((r,i)=>({id:String(input(i)?.id),record:fileRecord(r)}));refresh();};
            const interval=setInterval(()=>{if(node.graph&&!document.hidden)refresh();},450);
            node._compareDispose=()=>{clearInterval(interval);ui.destroy();};
            requestAnimationFrame(refresh);
        };
        Node.prototype.onConfigure=function(snapshot){
            oldConfigure?.apply(this,arguments);
            // Older canvases saved only the empty player widget. Do not use it as fps.
            const fps=this.widgets?.find(w=>w.name==="fps");
            if(fps && !(Number(fps.value)>=1 && Number(fps.value)<=240))fps.value=24;
        };
        Node.prototype.onExecuted=function(message){oldExecuted?.apply(this,arguments);if(Array.isArray(message?.comparison))this._compareResult?.(message.comparison,message.compare_active?.[0]);};
        Node.prototype.onRemoved=function(){this._compareDispose?.();return oldRemove?.apply(this,arguments);};
    }
});
