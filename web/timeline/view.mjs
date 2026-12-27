import {icon,btn as b,esc} from "./icons.mjs";
import {title,durationTime,timeCode} from "./model.mjs";
const divider='<i class="divider"></i>';
export const shell=()=>`
<header>
 <div class="brand">${icon("logo",25)}<strong>大炮视频剪辑</strong></div>${divider}
 <span class="subtitle" id="summary">线性时间线</span><div class="grow"></div>
 ${b("keys","book","快捷键","查看快捷键  ?","text-btn") }${b("export","save","导出 MP4","直接导出当前时间线，不启动后续工作流","secondary")}
 ${b("apply","check","应用剪辑","应用到节点  Ctrl + Enter","primary")}${b("close","x","","关闭  Esc")}
</header>
<main>
 <aside class="library panel">
  <div class="head">${icon("folder")}<b>素材箱</b><span id="count" class="badge">0</span><div class="grow"></div>${b("import","plus","导入","添加视频或音频","teal-light")}</div>
  <div id="bin"></div>
  <div id="drop">${icon("upload",21)}<span>拖入视频或音频</span><small>点击选择本地文件，可多选</small></div>
  <div id="sourceActions"></div>
 </aside>
 <section class="monitor panel">
  <div class="head">${icon("video")}<b>节目预览</b><span class="badge" id="canvasInfo"></span><div class="grow"></div>
   ${b("loop","loop","","循环播放选区或全片")}${b("full","full","","放大预览  F")}</div>
  <div id="viewport"><div id="screen"><video playsinline hidden></video><video playsinline hidden></video><audio preload="metadata"></audio></div>
   <div class="hero" id="hero">${icon("clip",44)}<strong>从一段视频开始</strong><span>导入素材后，在下方时间线上拖动或剪切</span>${b("import","plus","导入视频","","primary")}</div></div>
  <div class="playbar"><div class="timer"><button data-act="jump" id="clock" title="跳转到指定时刻">00:00:00:00</button><span>/</span><span id="end"></span></div>
   <div class="transport">${b("prev","prev","","上一帧  ←")}${b("play","play","","播放或暂停  空格","round")}${b("next","next","","下一帧  →")}</div>
   <div class="end-tools"><span id="frameStat"></span>${b("listen","sound","","预览静音，不影响成片")}</div>
  </div>
 </section>
 <aside class="settings panel">
  <div class="head tabs">${b("clipTab",null,"片段")}${b("canvasTab",null,"画布与输出")}<div class="grow"></div>${b("resetFx","reset","","重置本页参数")}</div>
  <div id="inspector"></div>
 </aside>
</main>
<div class="resize" role="separator" title="拖动调整时间线高度"></div>
<section class="timeline panel">
 <div class="tools">
  ${b("undo","undo","","撤销  Ctrl Z")}${b("redo","redo","","重做  Ctrl Shift Z")}${divider}
  ${b("split","cut","分割","在播放头处分割  Ctrl B / S") }${b("copy","copy","复制","复制片段  Ctrl D")}${b("remove","trash","删除","删除片段  Delete")}
  ${divider}${b("scenes","scene","自动分镜","识别所选视频内的硬切")}${b("mark","flag","","添加或移除标记  M")}
  ${divider}${b("in","enter","入点","选区起点  I")}${b("out","exit","出点","选区终点  O")}
  ${b("keep","crop","保留选区","只留下选区内的画面及声音")}${b("ripple","trash","删除选区","删除选区并合拢余下内容")}${b("clear","x","","清除选区  Alt X")}
  <div class="grow"></div>${b("snap","snap","","吸附播放头和剪辑边界  N")}${divider}
  ${b("fit","fit","","时间线适合窗口  Shift Z")}${b("less","minus","","缩小  -")}<input id="zoom" type="range" min="0" max="100" value="0" aria-label="时间线缩放">${b("more","plus","","放大  +")}
 </div>
 <div id="tracks">
  <div class="gutter">
   <div class="rulerInfo">${icon("clock",13)}<span id="units"></span></div>
   <div class="row video"><div><span>V1</span>主轨</div>${b("muteV","sound","","原声静音")}</div>
   <div class="row audio"><div><span>A1</span>声音</div>${b("muteA","sound","","独立音轨静音")}</div>
  </div>
  <div id="scroll"><div id="rail">
    <canvas id="ruler"></canvas><div id="mainTrack" class="lane"></div><div id="audioTrack" class="lane"></div>
    <div id="zone"></div><div id="head"><i></i></div><div id="target" hidden></div>
  </div></div>
 </div>
 <div class="footer"><span id="status"></span><div class="grow"></div><span id="range"></span><span class="footHint">拖两端裁剪 · 拖中间排序 · 空格播放</span></div>
</section>
<div id="context" role="menu" hidden></div>
<div id="toast" role="status" hidden></div>
<div id="busy" hidden><div class="spinner"></div><strong></strong>${b("abort","x","取消")}</div>
<div id="shade" hidden><section role="alertdialog" aria-modal="true" id="popup"></section></div>
<input type="file" id="files" multiple accept="video/*,audio/*,.mkv,.avi,.ts,.flac,.m4a,.webm,.mov" hidden>
`;
export const shortcuts=`<h2>键盘快捷键</h2><div class="keys">${[
 ["播放 / 暂停","空格"],["逐帧后退 / 前进","←  →"],["跳一秒","Shift ← →"],["首帧 / 片尾","Home / End"],["在播放头处分割","Ctrl B / S"],
 ["复制一份片段","Ctrl D"],["删除片段","Delete"],["复制 / 剪切 / 粘贴","Ctrl C / X / V"],["片段菜单","鼠标右键"],["向左 / 向右移一段","Alt ← →"],["设置入点 / 出点","I / O"],["清除选区","Alt X"],
 ["剪掉片头 / 片尾","Q / W"],["切点间跳转","↑  ↓"],["加标记 / 删标记","M"],["吸附开关","N"],["适合窗口","Shift Z"],
 ["缩放时间线","Ctrl 滚轮 / + −"],["撤销 / 重做","Ctrl Z / Ctrl Y"],["放大预览","F"],["应用剪辑","Ctrl Enter"],["返回","Esc"]
].map(([text,key])=>`<div>${text}<kbd>${key}</kbd></div>`).join("")}</div>`;
const select=(key,label,options,value)=>`<label class="field">${label}<select data-key="${key}" aria-label="${label}">${options.map(([k,v])=>`<option value="${k}" ${String(value)===String(k)?"selected":""}>${v}</option>`).join("")}</select></label>`;
const num=(key,label,v,min,max,step,unit="",precision=3)=>`<label class="num"><span>${label}</span><span class="input"><input type="number" aria-label="${label}" data-key="${key}" value="${+v.toFixed(precision)}" min="${min}" max="${max}" step="${step}"><small>${unit}</small></span></label>`;
const slider=(key,label,v,min,max,step,unit)=>`<div class="slider"><span>${label}</span><input type="range" aria-label="${label}滑块" data-slider="${key}" value="${v}" min="${min}" max="${max}" step="${step}">${num(key,label,v,min,max,step,unit,2)}</div>`;
const check=(key,label,v)=>`<label class="toggle"><input type="checkbox" data-key="${key}" ${v?"checked":""}>${label}</label>`;
const group=(name,s,extra="")=>`<section class="group"><h4>${name}<div class="grow"></div>${extra}</h4>${s}</section>`;
const fieldset=(...fields)=>`<div class="fields">${fields.join("")}</div>`;
const fits=[["contain","完整显示 · 补黑边"],["cover","铺满画幅 · 裁边"]];
const fieldsetSound=audio=>'<div class="pair voice-actions">'+(audio?b("detach","bars","分离原声","将本段声音放到 A1 并关闭本段原声","secondary"):"")+b("dub","swap","贴回原声","选择原始视频或音频，沿用本段入点、出点和变速","secondary")+"</div>";
export function inspector(p,m,r,tab){
    const master=p.master;
    if(tab==="canvas"){
        const ratio=["16:9","9:16","1:1","4:3","3:4","4:5","21:9"];
        return group("输出规格",`<div class="bigSize">${m.w} × ${m.h}<small>${+m.fps.toFixed(3)} fps</small></div>`+
            select("ratio","画面比例",[["source","跟随第一段"],...ratio.map(x=>[x,x])],master.ratio)+
            select("edge","长边",[ [0,"跟随第一段"],...[480,720,864,1080,1280,1920,2560,3840].map(x=>[x,x+" px"])],master.edge)+
            select("fit","画面适配",fits,master.fit)+
            select("fps","帧率",[[0,"跟随第一段"],...[23.976,24,25,29.97,30,50,59.94,60].map(x=>[x,x+" fps"])],master.fps)+
            select("quality","编码质量",[["high","高画质"],["normal","均衡"],["fast","快速预览"]],master.quality))+
            group("轨道与成片",check("muteVideo","关闭主轨原声",master.muteVideo)+check("muteAudio","关闭独立音轨",master.muteAudio)+
            `<p>成片长度以主轨为准，配音超出部分会截断。输出 H.264 + AAC，48 kHz 双声道。</p>
            <p>白模选段节点只取 2–30 秒，普通剪辑导出没有这个限制。</p>`);
    }
    if(!r)return `<div class="empty">${icon("clip",28)}<b>未选择片段</b>在时间线上选择片段，调整入点、出点、变速和声音。</div>`;
    const c=r.c,s=r.source,v=r.lane==="clips",d=r.n/m.fps;
    return group(`${v?"V1  视频":"A1  音频"} · 第 ${r.i+1} 段`,
        `<div class="filename" title="${esc(title(s))}">${esc(title(s))}</div>`+
        fieldset(num("in","原片入点",c.in,0,s.duration,.001,"秒",5),num("out","原片出点",c.out,0,s.duration,.001,"秒",5))+
        (!v?num("at","时间线起点",c.at,0,14400,.01,"秒"):"")+
        `<div class="facts"><span>成片时长</span><b>${+d.toFixed(3)} 秒</b><span>${r.n} 帧</span></div>`+
        slider("speed","速度",c.speed,.25,4,.05,"×"),
        b("focus", "eye","","定位到片头"))+
        (v?group("变换",`<div class="pair">${b("rotate","rotate",c.rotation+"°","顺时针旋转 90°","secondary")}${b("flip","mirror","水平镜像","水平翻转","secondary"+(c.flip?" on":""))}</div>`+
            select("fit","适配",[["default","跟随画布"],...fits],c.fit)+slider("zoom","缩放",Math.round(c.zoom*100),100,400,1,"%")+
            `<details ${c.x||c.y?"open":""}><summary>调整位置 · 可拖动画面</summary>${slider("x","横向",Math.round(c.x*100),-100,100,1,"%")}${slider("y","纵向",Math.round(c.y*100),-100,100,1,"%")}</details>`):"")+
        group("声音与淡化",(s.audio?slider("volume","音量",Math.round(c.volume*100),0,200,1,"%"):"<p>原素材没有音轨</p>")+
            fieldset(num("fadeIn","淡入",c.fadeIn,0,d,.1,"秒"),num("fadeOut","淡出",c.fadeOut,0,d,.1,"秒"))+
            (v?check("fadePicture","画面跟随淡入淡出",c.fadePicture)+fieldsetSound(s.audio):""),
            s.audio?b("mute",c.mute?"mute":"sound",c.mute?"已静音":"静音","","text-btn"+(c.mute?" on":"")):"");
}
export function library(p){
    return p.sources.map((s,i)=>`<article data-index="${i}" draggable="true" title="${esc(title(s))}">
        <div class="thumb"><canvas width="144" height="80"></canvas>${s.video?"":icon("bars",23)}<time>${durationTime(s.duration)}</time></div>
        <div class="details"><strong>${esc(title(s))}</strong><small>${s.video?`${s.width}×${s.height} · ${+s.fps.toFixed(2)} fps`:"音频"}${s.id==="@in"?" · 上游":""}</small>
        <div class="file-tools">${s.video?b("add","plus","主轨","追加到视频主轨"):""}${s.audio?b("voice","bars","声音","只加声音到当前播放头"):""}${b("mediaMore","dots","","重新关联 / 移除")}</div></div>
        </article>`).join("")||`<div class="empty">${icon("folder",29)}<b>还没有素材</b>可直接导入，也可以接入上游的加载视频节点。</div>`;
}
