"""Deterministic lettering in an explicitly selected rectangle; no model calls."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import math
import os

_windows_fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
_FONT_CANDIDATES = (Path('/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'), _windows_fonts / 'msyh.ttc', _windows_fonts / 'simhei.ttf', _windows_fonts / 'simsun.ttc')
FONT = next((path for path in _FONT_CANDIDATES if path.is_file()), _FONT_CANDIDATES[0])

def replace_text(source,destination,box,text,foreground='#000000',background='#ffffff'):
    if not isinstance(text,str) or not 1<=len(text.strip())<=200:raise ValueError('请填写1到200字的替换文字。')
    if not isinstance(box,list) or len(box)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in box) or not 0<=box[0]<box[2]<=1 or not 0<=box[1]<box[3]<=1:raise ValueError('请选择有效的文字区域。')
    import re
    if not re.fullmatch(r'#[0-9a-fA-F]{6}',foreground or '') or (background!='auto' and not re.fullmatch(r'#[0-9a-fA-F]{6}',background or '')):raise ValueError('文字与底色必须是六位颜色值，底色也可自动取样。')
    if not FONT.is_file():raise ValueError('缺少文字修正字体：'+str(FONT))
    with Image.open(source) as original:
        result=original.copy()
    if result.mode not in ('RGB','RGBA'):raise ValueError('当前图片格式不支持无损区域排字。')
    w,h=result.size;x1,y1,x2,y2=[round(v*s) for v,s in zip(box,[w,h,w,h])];cw,ch=x2-x1,y2-y1
    if cw<16 or ch<10:raise ValueError('选区太小，请框住完整文字并留少量边距。')
    automatic_background=background=='auto'
    if automatic_background:
        from statistics import median
        rgb=result.convert('RGB');samples=[]
        # Sample a thin exterior ring, so an existing flat lettering patch can
        # also be recolored to match the untouched surrounding balloon.
        for y in range(max(0,y1-3),min(h,y2+3)):
            for x in range(max(0,x1-3),min(w,x2+3)):
                if not (x1<=x<x2 and y1<=y<y2):samples.append(rgb.getpixel((x,y)))
        if not samples:
            samples=[rgb.getpixel(p) for p in [(x1,y1),(x2-1,y1),(x1,y2-1),(x2-1,y2-1)]]
        background='#'+''.join(f'{round(median(p[c] for p in samples)):02x}' for c in range(3))
    scale=3;pw,ph=cw*scale,ch*scale;pad=max(2,round(min(pw,ph)*.055));available=pw-2*pad
    patch=Image.new('RGB',(pw,ph),background);draw=ImageDraw.Draw(patch)
    def layout(font):
        lines=[]
        for raw in text.strip().split('\n'):
            row=''
            for char in raw:
                if row and draw.textlength(row+char,font=font)>available:lines.append(row);row=char
                else:row+=char
            lines.append(row)
        metrics=[draw.textbbox((0,0),row or ' ',font=font,stroke_width=0) for row in lines]
        heights=[max(1,m[3]-m[1]) for m in metrics];gap=round(font.size*.18)
        return lines,metrics,heights,gap,sum(heights)+gap*max(0,len(lines)-1)
    selected=None;low=max(8,scale*3);high=min(ph,pw)
    while low<=high:
        size=(low+high)//2
        font=ImageFont.truetype(str(FONT),size);lines,metrics,heights,gap,total=layout(font)
        if total<=ph-2*pad and all(m[2]-m[0]<=available for m in metrics):selected=(font,lines,metrics,heights,gap,total);low=size+1
        else:high=size-1
    if selected is None:raise ValueError('文字无法在此选区中清晰排下，请扩大选区或缩短文字。')
    font,lines,metrics,heights,gap,total=selected;y=(ph-total)/2
    for row,m,height in zip(lines,metrics,heights):
        draw.text(((pw-(m[2]-m[0]))/2-m[0],y-m[1]),row,font=font,fill=foreground,stroke_width=0,stroke_fill=foreground);y+=height+gap
    patch=patch.resize((cw,ch),Image.Resampling.LANCZOS)
    if result.mode=='RGBA':patch=patch.convert('RGBA')
    result.paste(patch,(x1,y1));Path(destination).parent.mkdir(parents=True,exist_ok=True);result.save(destination)
    return {'pixel_box':[x1,y1,x2,y2],'font':str(FONT),'font_pixels':round(font.size/scale,2),'lines':lines,'foreground':foreground,'background':background,'automatic_background':automatic_background}
