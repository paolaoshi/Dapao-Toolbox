"""Optional strict spot-color output for an explicitly named book accent.

Only active for the single-accent palette with an unambiguous textual choice.
Unknown/ambiguous color descriptions remain untouched; semantic object placement
still needs visual review. No model, dependency or source image is changed.
"""
import re
import torch

COLORS = {
    '红': (0., '朱红|鲜红|猩红|正红|红色|红'),
    '橙': (30., '橙红|橙色|橘色|橙|橘'),
    '黄': (60., '明黄|金黄|黄色|黄'),
    '绿': (120., '翠绿|碧绿|绿色|绿'),
    '青': (180., '青色|青绿|青'),
    '蓝': (240., '宝蓝|深蓝|蓝色|蓝'),
    '紫': (285., '紫罗兰|紫色|紫'),
}

def explicit_accent(data):
    settings=data.get('comic_settings',{})
    if settings.get('🌈色彩')!='黑白加单一强调色':return None
    # A strong style reference governs its own palette.
    if settings.get('🧲参考模式')=='强参考':return None
    text=str(data.get('style',''))
    found=set()
    for sentence in re.split(r'[。；;\n]',text):
        if not re.search(r'唯一(?:的)?(?:强调色|彩色)|只保留',sentence):continue
        for name,(_,terms) in COLORS.items():
            if re.search(terms,sentence):found.add(name)
    return next(iter(found)) if len(found)==1 else None

def enforce_accent(images,name):
    rgb=images[...,:3];mx=rgb.max(-1).values;mn=rgb.min(-1).values;delta=mx-mn
    safe=delta.clamp_min(1e-6);r,g,b=rgb.unbind(-1)
    hue=torch.where(mx==r,((g-b)/safe)%6,torch.where(mx==g,(b-r)/safe+2,(r-g)/safe+4))*60
    distance=(hue-COLORS[name][0]+180)%360-180
    # A narrow hue band excludes warm skin/wood from a red accent. Feathering
    # retains antialiased edges without tinting the rest of the page.
    band=((18-distance.abs())/6).clamp(0,1)
    saturation=delta/mx.clamp_min(1e-6)
    weight=band*((saturation-.22)/.14).clamp(0,1)
    gray=(r*.299+g*.587+b*.114).unsqueeze(-1)
    out=gray+(rgb-gray)*weight.unsqueeze(-1)
    return torch.cat((out,images[...,3:]),-1) if images.shape[-1]>3 else out
