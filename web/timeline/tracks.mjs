import {clamp,title,timeCode,durationTime} from "./model.mjs";
import {icon,esc} from "./icons.mjs";

function surface(canvas,w,h){
    const d=Math.min(window.devicePixelRatio||1,2);
    canvas.style.width=w+"px";canvas.style.height=h+"px";
    canvas.width=Math.max(1,Math.round(w*d));canvas.height=Math.max(1,Math.round(h*d));
    const ctx=canvas.getContext("2d");ctx.scale(d,d);return ctx;
}
export function shot(ctx,item,fraction,x,y,w,h){
    const img=item?.img;
    if(!img||!img.naturalWidth)return;
    const i=clamp(Math.floor(fraction*item.count),0,item.count-1);
    ctx.drawImage(img,(i%8)*144,Math.floor(i/8)*80,144,80,x,y,w,h);
}
const labelFor=(f,fps,step)=>{
    if(step<fps*.5)return timeCode(f,fps).slice(f>=3600*fps?0:3);
    const s=Math.round(f/fps);return durationTime(s);
};
export class Tracks {
    constructor($,cache){
        this.$=$;this.cache=cache;this.scale=1;this.offset=13;this.zoom=0;
        this.sc=$("scroll");this.rail=$("rail");this.pieces=[];
        this.sc.addEventListener("scroll",()=>this.paint());
    }
    pixel(frame){return this.offset+frame*this.scale;}
    at(clientX){return Math.round((clientX-this.rail.getBoundingClientRect().left-this.offset)/this.scale);}
    zoomTo(value,x){
        const frame=x!=null?this.at(x):this.frame;
        const pixel=x!=null?x-this.sc.getBoundingClientRect().left:clamp(this.pixel(frame)-this.sc.scrollLeft,0,this.sc.clientWidth);
        this.zoom=clamp(value,0,100);this.$("zoom").value=this.zoom;
        this.resize();this.sc.scrollLeft=Math.max(0,this.pixel(frame)-pixel);this.paint();
    }
    resize(){
        if(!this.m)return;
        const w=Math.max(40,this.sc.clientWidth-2*this.offset);
        const max=Math.min(6e6,Math.max(w,this.m.extent*22));
        const width=w*Math.pow(max/w,this.zoom/100);
        this.scale=width/this.m.extent;this.rail.style.width=width+2*this.offset+"px";
        for(const [el,r] of this.pieces){
            el.style.left=this.pixel(r.start)+"px";el.style.width=Math.max(1,r.n*this.scale-1)+"px";
        }
        for(const tip of this.rail.querySelectorAll(".lane-tip"))tip.style.width=this.sc.clientWidth+"px";
        this.paint();this.seek(this.frame);
    }
    build(p,m,selection,frame,range){
        this.plan=p;this.m=m;this.frame=frame;this.range=range;this.pieces=[];
        const draw=(lane,rows,muted)=>{
            const track=this.$(lane);
            track.innerHTML=rows.map(r=>{
                const c=r.c, v=r.lane==="clips", silent=c.mute||!c.volume||muted||!r.source.audio;
                const name=esc(title(r.source)), speed=c.speed!==1?` · ${c.speed}×`:"";
                const info=`${name} · ${(r.n/m.fps).toFixed(2)}s${speed}`;
                return `<div class="piece ${selection===c.id?"sel":""}" data-lane="${r.lane}" data-pos="${r.i}" title="${info}"><canvas></canvas>
                    <span class="bar">${icon(silent?"mute":v?"clip":"bars",12)}${String(r.i+1).padStart(2,"0")}　${info}</span>
                    <i class="grip" data-grip="in" title="拖动裁剪片头"></i><i class="grip" data-grip="out" title="拖动裁剪片尾"></i></div>`;
            }).join("")||`<div class="lane-tip">${icon(lane==="mainTrack"?"video":"bars",15)}${lane==="mainTrack"?"从素材箱拖入视频":"拖入配音，或从视频中单独添加声音"}</div>`;
            [...track.querySelectorAll(".piece")].forEach((el,i)=>this.pieces.push([el,rows[i]]));
        };
        draw("mainTrack",m.rows,p.master.muteVideo);draw("audioTrack",m.sounds,p.master.muteAudio);
        this.$("units").textContent=+m.fps.toFixed(2)+" fps";
        this.resize();
    }
    paint(){
        const m=this.m;
        if(!m)return;
        const left=this.sc.scrollLeft,w=this.sc.clientWidth,right=left+w,scale=this.scale;
        const ruler=this.$("ruler"),ctx=surface(ruler,w,35);
        ctx.font="11px Consolas, monospace";ctx.textBaseline="top";ctx.fillStyle="#191c22";ctx.fillRect(0,0,w,35);
        const ideal=84/scale, intervals=[1,2,5,10,15,20,...[1,2,5,10,15,30,60,120,300,600,1200,1800,3600,7200,14400].map(x=>x*m.fps)].sort((a,b)=>a-b);
        const step=intervals.find(x=>x>=ideal)||intervals.at(-1);
        const div=step<=5?Math.round(step):5;
        const tick=step/div;
        const end=Math.ceil((right-this.offset)/scale/tick);
        for(let i=Math.max(0,Math.floor((left-this.offset)/scale/tick));i<=end;i++){
            const f=Math.round(i*tick),x=Math.round(this.pixel(f)-left), major=i%div===0;
            ctx.fillStyle=major?"#8793a4":"#4d5664";ctx.fillRect(x,major?22:28,1,major?11:5);
            if(major){ctx.fillStyle="#a4afbe";ctx.fillText(labelFor(f,m.fps,step),x+4,6);}
        }
        for(const f of this.plan.markers){
            const x=this.pixel(f)-left;ctx.fillStyle="#f6be60";ctx.beginPath();ctx.moveTo(x,33);
            ctx.lineTo(x-5,24);ctx.lineTo(x,19);ctx.lineTo(x+5,24);ctx.fill();
        }
        for(const [el,r] of this.pieces){
            const canvas=el.querySelector("canvas"),start=this.pixel(r.start),width=r.n*scale;
            if(start>right||start+width<left){canvas.width=1;canvas.hidden=true;continue;}
            const off=Math.max(0,left-start), visible=Math.min(width-off,right-start);
            const bar=el.querySelector(".bar");
            bar.style.left=off+"px";bar.style.width=Math.max(1,visible-5)+"px";
            const h=el.clientHeight-26;
            if(visible<3||h<3){canvas.hidden=true;continue;}
            canvas.hidden=false;
            const cx=surface(canvas,visible,h),c=r.c,s=r.source,item=this.cache.get(c.src);
            canvas.style.left=off+"px";
            const picture=r.lane==="clips", silent=c.mute||!c.volume||(picture?this.plan.master.muteVideo:this.plan.master.muteAudio);
            const h1=picture?Math.round(h*(s.audio&&h>28 ? .7 : 1)):0,hw=h-h1;
            const at=x=>clamp((c.in+(c.out-c.in)*(off+x)/width)/s.duration,0,1);
            if(picture){
                const cell=Math.max(45,Math.round(h1*1.8));
                for(let x=-off%cell;x<visible;x+=cell){
                    shot(cx,item,at(x+cell*.45),x,0,cell,h1);
                    cx.fillStyle="#0d192828";cx.fillRect(x,0,cell,h1);
                    cx.fillStyle="#ffffff16";cx.fillRect(x,0,1,h1);
                }
            }
            if(hw>1){
                const peaks=item?.peaks||[];
                cx.fillStyle=silent?"#646e7a":picture?"#8dbdea":"#58d6bb";
                if(peaks.length&&!silent){
                    for(let x=0;x<visible;x+=3){
                        const p=peaks[Math.min(peaks.length-1,Math.floor(peaks.length*at(x)))];
                        const t=(x+off)/scale/m.fps;
                        const gain=Math.min(c.fadeIn?t/c.fadeIn:1,c.fadeOut?(r.n/m.fps-t)/c.fadeOut:1,1);
                        const len=clamp(Math.round(p/255*hw*c.volume*gain),1,hw);
                        cx.fillRect(x,h1+(hw-len)/2,1.8,len);
                    }
                }else cx.fillRect(0,h1+hw/2,visible,1);
            }
            for(const [fade,x,dir] of [[c.fadeIn,-off,1],[c.fadeOut,width-off,-1]]){
                if(!fade)continue;
                cx.fillStyle="#040910a8";cx.beginPath();cx.moveTo(x,0);cx.lineTo(x,h);
                cx.lineTo(x+dir*Math.min(width,fade*scale*m.fps),0);cx.fill();
            }
        }
    }
    seek(frame,scroll=false){
        if(!this.m)return;
        this.frame=frame;
        const x=this.pixel(frame);
        this.$("head").style.left=x-1+"px";
        const zone=this.$("zone"),[a,b]=this.range;
        zone.hidden=a==null&&b==null;
        if(!zone.hidden){zone.style.left=this.pixel(a??0)+"px";zone.style.width=(Math.max(0,(b??this.m.end)-(a??0))*this.scale)+"px";}
        if(scroll&&(x<this.sc.scrollLeft||x>this.sc.scrollLeft+this.sc.clientWidth-6))
            this.sc.scrollLeft=Math.max(0,x-this.sc.clientWidth*.2);
    }
    indicator(frame){
        this.$("target").hidden=frame==null;
        if(frame!=null)this.$("target").style.left=this.pixel(frame)+"px";
    }
}
