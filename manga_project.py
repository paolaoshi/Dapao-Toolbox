"""Persistent manga pages and serial ComfyUI jobs. No model inference in this module."""
import asyncio
import copy
import hashlib
import io as byteio
import json
import math
import re
import threading
import time
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree
from urllib.parse import quote
from .manga_book_export import export_book
from .manga_palette import explicit_accent,enforce_accent
from .manga_region_geometry import validate_polygon,polygon_box,polygon_mask
from .manga_quality import review_stamp,quality_state,annotate_quality,validate_review,needs_ai_review

import folder_paths
import nodes
import numpy as np
import torch
from PIL import Image
from aiohttp import web
from comfy_api.latest import io
from server import PromptServer
import execution

LOCK = threading.RLock()
ACTIVE = {}

def root():
    p = Path(folder_paths.get_user_directory()) / 'default' / 'manga_series'
    p.mkdir(parents=True, exist_ok=True)
    return p

def project_path(key):
    if not re.fullmatch(r'[\w\-]{1,80}', str(key), re.UNICODE):
        raise ValueError('作品编号仅支持文字、数字、下划线和短横线，最多80字。')
    return root() / str(key)

def load(key):
    p = project_path(key) / 'project.json'
    return json.loads(p.read_text('utf-8')) if p.exists() else None

def write(key, data):
    with LOCK:
        p = project_path(key); p.mkdir(parents=True, exist_ok=True)
        data['updated_at'] = time.time()
        target = p / 'project.json'
        tmp = p / ('project.' + uuid.uuid4().hex + '.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf-8')
        tmp.replace(target)

def snapshot(key, data, reason):
    p = project_path(key) / 'revisions'; p.mkdir(exist_ok=True)
    (p / (str(time.time_ns()) + '-' + reason + '.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')

def remember_render_state(item):
    if item.get('history') and item.get('rendered_rev')==item.get('rev',0):
        item['history'][-1]['ticket'].setdefault('page_snapshot',{k:copy.deepcopy(item[k]) for k in ('title','summary','prompt','panels','seed') if k in item})

def export_project(key, formats, partial=False, require_confirmed=False):
    with LOCK:
        data=load(key)
        if not data:raise ValueError('作品不存在。')
        result=export_book(data,image_path,Path(folder_paths.get_output_directory())/'manga_series'/key/'exports',formats,partial,require_confirmed)
        data.setdefault('exports',[]).append(result);write(key,data)
        return result

def source_text(text, name):
    if not name.strip():
        return text.strip()
    base = Path(folder_paths.get_input_directory()).resolve()
    p = (base / name).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise ValueError('小说文件不存在，请重新上传。')
    ext = p.suffix.lower()
    if ext in ('.txt','.md'):
        raw = p.read_bytes()
        encodings=('utf-16',) if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ('utf-8-sig','gb18030')
        for enc in encodings:
            try:
                value = raw.decode(enc); break
            except UnicodeError:
                continue
        else:
            raise ValueError('文本编码无法识别，请保存为 UTF-8 TXT。')
    elif ext == '.docx':
        with zipfile.ZipFile(p) as z:
            xml = ElementTree.fromstring(z.read('word/document.xml'))
            value = '\n'.join(''.join(t.itertext()) for t in xml.iter() if t.tag.endswith('}p'))
    elif ext == '.epub':
        with zipfile.ZipFile(p) as z:
            container = ElementTree.fromstring(z.read('META-INF/container.xml'))
            opf = next(x.attrib['full-path'] for x in container.iter() if x.tag.endswith('}rootfile'))
            doc = ElementTree.fromstring(z.read(opf))
            items = {x.attrib['id']:x.attrib['href'] for x in doc.iter() if x.tag.endswith('}item')}
            texts=[]
            for x in doc.iter():
                if x.tag.endswith('}itemref'):
                    name=(Path(opf).parent/items[x.attrib['idref']]).as_posix()
                    html=ElementTree.fromstring(z.read(name))
                    texts.append(' '.join(html.itertext()))
            value='\n\n'.join(texts)
    else:
        raise ValueError('支持 TXT、Markdown、DOCX、EPUB；扫描图片PDF请先转为文本。')
    return value.strip()

def image_path(desc):
    base=Path(folder_paths.get_output_directory()).resolve()
    p=(base/desc.get('subfolder','')/desc['filename']).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise ValueError('角色参考图不存在，请重新生成或选择有效版本。')
    return p

def capture_references(key, references):
    result={}
    for i,im in references.items():
        if im is None or min(im.shape[1:3])<=1:continue
        sub=f'manga_series/{key}/reference_inputs';dest=Path(folder_paths.get_output_directory())/sub
        dest.mkdir(parents=True,exist_ok=True)
        path=dest/(i+'.png')
        Image.fromarray((im[0].detach().cpu().numpy().clip(0,1)*255).astype(np.uint8)).save(path)
        result[i]={'filename':path.name,'subfolder':sub,'type':'output'}
    return result

def load_tensor(desc):
    im=Image.open(image_path(desc)).convert('RGB')
    im.thumbnail((2048,2048))
    return torch.from_numpy(np.array(im).astype(np.float32)/255.0).unsqueeze(0)

def neutral_gray(image):
    gray=(image[...,:3]*image.new_tensor([.2126,.7152,.0722])).sum(dim=-1,keepdim=True)
    return gray.expand(*gray.shape[:-1],3)

def monochrome_description(text):
    for color,gray in [('亮黄色','浅灰色'),('深棕色','深灰色'),('深蓝色','深灰色'),('栗色','中灰色'),('黄色','浅灰色'),('棕色','深灰色'),('蓝色','中灰色'),('红色','中灰色'),('绿色','中灰色'),('米白','浅灰'),('深棕','深灰')]:text=text.replace(color,gray)
    return re.sub(r'\b(yellow|brown|chestnut|red|blue|green|beige|golden|purple|orange|pink|burgundy)\b','gray',text,flags=re.I)

def page_assets(data,page):
    text=json.dumps({k:page.get(k) for k in ('summary','prompt','panels')},ensure_ascii=False).lower()
    return [a for a in data.get('visual_bible',[]) if any(str(word).lower() in text for word in [a['name'],*a.get('aliases',[])] if word)]

def asset_signature(assets):
    return hashlib.sha256(json.dumps(assets,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def visible_assets(data,panels):
    text='\n'.join(p.get('prompt','') for p in panels).lower();result=[]
    negative=r'(?:\b(?:no|without|exclude|excluding)|\bnot\s+(?:in|at|inside)|不出现|不要|没有|禁止|并非)\s*(?:(?:a|an|any|the)\s+)?$'
    for asset in data.get('visual_bible',[]):
        found=False
        for word in [asset['name'],*asset.get('aliases',[])]:
            if not word:continue
            for match in re.finditer(re.escape(str(word).lower()),text):
                if re.search(negative,text[max(0,match.start()-50):match.start()]):continue
                if re.match(r'\s*(?:is\s+)?off[- ]screen\b',text[match.end():]):continue
                found=True;break
            if found:break
        if found:result.append(asset)
    return result

def scoped_reference_plan(data,plan,panels):
    """Keep generic references, but do not carry named off-screen identities/scenes."""
    plan=copy.deepcopy(plan);present={c for p in panels for c in p.get('characters',[])}
    shown=visible_assets(data,panels)
    kept=[];omitted=[]
    for slot in plan.get('slots',[]):
        name=slot.get('name','');role=slot.get('role','');active=True
        if role=='角色':
            matches=[c for c in data.get('characters',[]) if c['name']==name]
            if matches:active=any(c['id'] in present for c in matches)
        elif role in ('场景','道具'):
            matches=[a for a in data.get('visual_bible',[]) if name in [a['name'],*a.get('aliases',[])]]
            if matches:active=any(a in shown for a in matches)
        (kept if active else omitted).append(slot)
    plan['slots']=kept
    return plan,omitted

def region_prompt(data,page,index,edit_request='',preserve_geometry=True):
    panel=page['panels'][index];settings=data.get('comic_settings',{})
    characters=[c['name']+': '+c['appearance'] for c in data['characters'] if c['id'] in panel.get('characters',[])]
    style=(data.get('character_render_style') or '').strip() or data.get('style') or settings.get('🎨漫画风格','按画风参考')
    if edit_request.strip():
        visible_request=edit_request.strip().replace('选区','局部画面')
        framing=('保持原图该位置的比例、镜头与周围线条连续，只改变下面明确指定的对象。' if preserve_geometry else '这是整个分格重新绘制：按本次要求重新安排镜头远近、主体比例和构图，不强制沿用旧图裁切。主体和指定完整的手脚必须完整放在本格画面内，并留出要求的边距。')
        return ('单幅连续漫画画面，原有物体与背景自然连贯，没有任何新增矩形框、边框、画中画或修补窗口。'+framing+'\n'
                '需要呈现的可见画面：'+visible_request+'\n本格已有角色的固定身份：'+('; '.join(characters) or '本格未指定角色，不添加人物')+'。这些身份信息仅约束本次画面中实际出现的人物或身体部位，不要求补画未出现的全身。明确局部修改优先于原有动作；年龄、发型、衣着与有无胡须等身份设定继续继承。\n画风：'+style+
                '\n只描述真正可见的物体、动作、材质与背景。输出绘制稿时省略软件操作、蒙版、噪声遮罩和坐标框等技术说明，这些均不是画面内容。如果本次明确只改手部特写，就只接续原手臂与手掌，不绘制全身小人；完整动作格仍按本次要求绘制完整人物；画面不出现任何修复框轮廓。')
    details=' '.join([panel['prompt'],' Characters: '+'; '.join(characters),' Style: '+style])
    assets=visible_assets(data,[panel])
    if assets:details+=' Fixed designs (only draw assets present in this scene; current action determines installed/missing/damaged states): '+json.dumps(assets,ensure_ascii=False)
    if settings.get('🌈色彩') in ('黑白网点','黑白摄影'):
        details=monochrome_description(details)+' Strictly neutral grayscale black and white manga, screentone shading.'
    lettering='No lettering or speech bubbles.'
    if panel.get('dialogue'):
        lettering='One speech bubble, exact Chinese text: '+json.dumps(panel['dialogue'],ensure_ascii=False)+'. '+panel.get('bubble','')
        lettering+=' '+settings.get('🔤对白字形','清晰黑体')+'，'+settings.get('↕️文字排布','横排')+'。'
        lettering+=' Keep every letter and the entire speech bubble safely inside the selected panel, with at least 15 percent inset from the image edges. Surrounding context is not available for lettering. Never crop text at the panel boundary; leave open space for the bubble instead of enlarging the face into it.'
        lettering+=' Use large readable text comparable to the neighboring panels. Wrap Chinese dialogue into short lines of roughly 7 to 10 characters; never shrink a full sentence onto one tiny line. Letter height should be about 4 percent of this panel height, with enough blank space for the complete bubble.'
    elif settings.get('💬文字方式')=='留白气泡后期加字':lettering='One empty speech bubble, no text.'
    return 'Single uninterrupted manga illustration inside the selected existing panel. '+details+' '+lettering+' Preserve the surrounding page context. This is one scene only: no additional panels, inset pictures, horizontal divider lines, gutters or internal frames. Style reference supplies drawing medium, linework and color treatment only; never copy its location, weather or background objects. The current panel prompt determines the actual setting and weather.'

def object_state_basis(data, through_index):
    # Story edits invalidate derived state; image-only local fixes do not.
    story=[{k:p.get(k) for k in ('id','rev','summary','prompt','panels')} for p in data['pages'][:through_index]]
    return hashlib.sha256(json.dumps(story,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def carried_object_states(data, page):
    for previous in reversed(data['pages'][:page['index']-1]):
        record=previous.get('continuity_state')
        if record and record.get('basis')==object_state_basis(data,previous['index']):
            return {'through_page':previous['index'],'objects':copy.deepcopy(record.get('objects',{}))}
    return {'through_page':0,'objects':{}}


def single_page_direction(data, page):
    direction=data.get('comic_direction','')
    current=copy.deepcopy({k:page[k] for k in ('index','title','summary','panels')})
    # A directory caption may predate a manual prompt edit. The editable prompt
    # is authoritative for drawing; do not send a stale caption as a second script.
    for panel_index,panel in enumerate(current['panels']):
        panel.pop('note',None)
        if panel_index:
            panel['prompt']+='\n同页状态接续：本格在第'+str(panel_index)+'格之后。按前面已发生的动作继承当前可见人物的随身物品、衣着和当前可见道具的装载、绑绳、覆盖、开合及修复状态；除非本格明确解除、交付或放下，否则不能因本格省略重复说明就让它们消失。只继承状态，不重复前格动作，不带入本格未出场的人物或道具。'
        identities=[]
        for character in data['characters']:
            if character['id'] not in panel.get('characters',[]):continue
            # Character-sheet placement is not a costume/identity feature and
            # must not turn a story panel into another design sheet.
            appearance=character.get('appearance','')
            appearance=re.sub(r'全身视图[^。]*。?','',appearance)
            appearance=re.sub(r'右侧仅一张[^。]*。?','',appearance)
            identities.append(character['name']+'（'+character['id']+'）：'+appearance)
        if identities:
            panel['prompt']+='\n本格身份锁定：'+'；'.join(identities)+'。身份只用于本格实际可见的人物部位；手部或物件特写不得因此增加脸、全身人物或设定图。'
        props=[a['name']+'：'+a['appearance'] for a in visible_assets(data,[panel]) if a.get('kind')=='道具']
        if props:
            panel['prompt']+='\n本格实际出场道具固定外形：'+'；'.join(props)+'。这里只继承外形，当前已修补、打开、装载等状态严格按本格剧情，不复制参考图的旧状态。'
    present={c for p in page['panels'] for c in p.get('characters',[])}
    cast=[{k:c[k] for k in ('id','name','appearance','source_facts') if k in c} for c in data['characters'] if c['id'] in present]
    if data.get('comic_settings',{}).get('🌈色彩') in ('黑白网点','黑白摄影'):
        for c in cast:c['appearance']=monochrome_description(c['appearance'])
        for p in current['panels']:p['prompt']=monochrome_description(p['prompt'])
    assets=page_assets(data,page)
    # Prior story events describe state transitions, not extra shots to draw.
    # A fixed prop design alone cannot tell the director that a missing part
    # was installed, a broken device repaired, or an object handed over.
    state_record=carried_object_states(data,page)
    state_text=json.dumps({'page':current,'assets':assets},ensure_ascii=False).lower()
    available_states=state_record['objects']
    relevant_names=[name for name in available_states if name.lower() in state_text]
    state_names=list(dict.fromkeys(relevant_names+list(available_states)[-8:]))[:20]
    state_record={**state_record,'objects':{name:available_states[name] for name in state_names},'stored_object_count':len(available_states)}
    preceding=[]
    # Carry every unsummarized planned event into the next state update. Once
    # saved, a compact ledger carries older facts instead of a sliding window.
    for previous in data['pages'][state_record['through_page']:page['index']-1]:
        preceding.append({'page':previous['index'],'summary':previous.get('summary',''),
            'events':[p.get('note','') for p in previous['panels'] if p.get('note')]})
    # Preserve source details that a compressed storyboard can leave implicit.
    # Bound context to this segment and its predecessor; never ask for new panels.
    source_context=[]
    source_segment=page.get('source_segment')
    source_chunks=data.get('source_chunks',[])
    if isinstance(source_segment,int) and 1 <= source_segment <= len(source_chunks):
        for si in range(max(0,source_segment-2),source_segment):
            source_context.append({'segment':si+1,'text':str(source_chunks[si])[:6000]})
    request='整本漫画中的当前一页，分镜已经规划。只绘制这一页，不扩写前后页，不把整本缩成一张。\n'+json.dumps({'page':current,'locked_characters':cast,'locked_world_assets':assets,'source_context':source_context,'carried_object_states':state_record,'preceding_story_events':preceding,'page_extra':page.get('prompt',''),'locked_book_supplement':data.get('style','')},ensure_ascii=False)
    request+='\ncarried_object_states记录此前已发生的持续物件状态。即使最近几页没重提，绑着的绳、修好的部件、装入的物品和持有关系也不能自动恢复初始状态；只有当前分镜明确解除或改变时更新。它是辅助记忆，原文事实、当前用户明确修改与锁定外观优先。状态只约束本格实际入镜物品，不因此添加物品或人物。'
    request+='\nlocked_book_supplement是用户在本书补充说明中的要求，必须与核心点选设置一起传入最终绘制稿，不能只用于前期拆页。当前页逐格内容、用户手动保存的区域布局与明确局部要求优先；补充说明中的全书故事背景不表示本页要绘制其他章节。当前分镜已指定景别与机位时照此编译，不为默认镜头节奏擅自增加近景、特写或改变动作。'
    if data.get('comic_settings',{}).get('🧩分格方式')=='跨格连续场景':
        request+='\n跨格连续场景的画面结构是先构成一张完整环境全景，再用细线分成时间区域，同一人物在不同区域表现不同时刻。全页固定一台相机、同一视平线、同一焦距与人物比例；场景中原有的长结构与背景线条跨区域连续，整页保持同一套空间透视；只使用当前故事已有的环境物件，不凭空添加柜台或其他场景道具。不是把四个各有独立透视的镜头并排。不能为手中零件或收尾表情突然放大人物、改特写；当前页若有明确的用户分镜例外才采用例外。每区文字和动作仍按本页已保存内容和阅读顺序推进。'
    if source_context:request+='\nsource_context是当前页及前一段的原文依据，仅用于澄清本页省略的物品固定外形、指代对象与动作阶段，例如提手属于哪个物件、雨伞颜色、车轮数量。不得把原文其他事件添加为本页新分格。用户当前已保存的明确局部修改、角色锁定及核心风格设置优先；没有明确修改的原文事实需保留。当前页没有发生的后续动作不得提前绘制。'
    if preceding:request+='\npreceding_story_events仅提供此前已经发生的状态变化，不是本页分格、人物或对白。已经安装的部件、修好的装置、交付的物件，在本页没有明确拆卸、再次损坏或转交时继续保持结果，不能默认退回最初缺失或损坏状态。道具固定外观只约束设计，不把起始状态永久锁死。只画page列出的当前事件；不要复制前页镜头，不把前页角色带进本格。'
    if assets:request+='\n固定道具与场景设计约束外形、尺寸和结构，逐格剧情决定缺失、安装、打开、修好等状态。不因同类词语改成另一种物件，不把未在该格出场的资产加入画面。前页道具/场景参考只继承对应外形，绝不复制前页人物、分格、动作、对白或状态。'
    request+='\n角色身份严格继承已锁定外貌与角色图，不把下巴的排线、阴影或灰阶纹理扩写成胡须，不自行新增小胡子、山羊胡、眼镜或面部伤疤；这些特征只有锁定设定或当前剧情明确要求时才出现。'
    if '用户原始需求：' in direction:
        head,rest=direction.split('用户原始需求：',1)
        tail=rest.split('本次编剧任务：',1)[-1]
        direction=head+'用户原始需求：\n'+request+'\n本次编剧任务：\n'+tail
    else:direction=request+'\n'+data['style']
    # Planning retains the original reference analysis. Rendering receives the
    # current scoped images instead: slot numbers may be reused for cast sheets,
    # so repeating the old Picture N prose would mislabel those new images.
    # Manual visual regions are authoritative for this page, even if the book
    # originally used a fixed default panel density.
    count=len(page['panels'])
    direction=re.sub(r'🔢格数：[^\n]*',f'🔢格数：{count}',direction)
    direction=re.sub(r'准确\d+格',f'准确{count}格',direction)
    direction=re.sub(r'画面准确包含\d+个实际分格',f'画面准确包含{count}个实际分格',direction)
    constraints=[f'本页可视化分区最终共有{count}个叙事区域，按下面逐区内容绘制；整本格数偏好不覆盖本页已保存区域。']
    constraints.append('每格最终【画面内容】必须在人物第一次出现时，直接把该人物的性别、发型、关键服装与动作写在同一句里；不能只写名字或c1/c2/c3，也不能只把外貌放在全局角色表。逐人绑定动作与外观，不让另一个角色代演。多人同框时分别写清每人的位置、外观与动作；手部/物件特写只写可见的袖口等身份线索，不额外补齐人物。所有这类身份说明均为绘制指导，不印在漫画上。')
    constraints.append('本格出现固定道具时，在最终【画面内容】里写出该道具的关键结构和当前剧情状态，不能只写道具名称。外形相同不代表状态倒退：参考图中的未修好、空箱、装满或捆绳状态不得覆盖本格明确事件。')
    constraints.append('输出每一格前检查前格造成的持续变化：绳子绑上后、罩子套上后、物品装入后、人物拿起账本或工具后，后格仍显示这些状态，直到明确解开、移除、取出或放下。把需要持续显示的关键状态写进每格最终【画面内容】，不能只在全页设定中声明。当前镜头不包含该对象时不强行补画；明确发生的状态变化优先于旧参考。')
    for i,panel in enumerate(page['panels'],1):
        visible=[c['name'] for c in data['characters'] if c['id'] in panel.get('characters',[])]
        absent=[c['name'] for c in data['characters'] if c['id'] not in panel.get('characters',[])]
        constraints.append(f'第{i}格具名角色：'+('、'.join(visible) or '无，按本格拍摄对象绘制')+'；本格不出现：'+('、'.join(absent) or '无额外人物')+'。无名群众仅在本格明确要求时出现，不能把其他格的角色提前画入。')
        frame_assets=visible_assets(data,[panel])
        offscreen=[a['name'] for a in assets if a['kind']=='道具' and a not in frame_assets]
        if offscreen:constraints.append(f'第{i}格不额外摆放以下主道具的完整主体：'+'、'.join(offscreen)+'。固定设定不表示每格都出场；局部特写仍按本格实际对象绘制。')
        if panel.get('bbox'):
            left,top,right,bottom=panel['bbox']
            span='横跨整页宽度的通栏格' if left<=.06 and right>=.94 else '指定区域分格'
            constraints.append(f'第{i}格：{span}；左边{left:.0%}，上边{top:.0%}，右边{right:.0%}，下边{bottom:.0%}，宽{right-left:.0%}、高{bottom-top:.0%}。坐标以整页左上角为原点。')
            constraints.append(f'第{i}格边框与叠层表现：'+str(panel.get('shape') or data.get('comic_settings',{}).get('🧩分格方式','按风格自动'))+'。坐标是该镜头的占位包围盒，不自动等于矩形黑框。')
        empty_text='不印文字；按本格bubble说明保留空白气泡，供后期加字。' if data.get('comic_settings',{}).get('💬文字方式')=='留白气泡后期加字' else '无对白，不放气泡。'
        constraints.append(f'第{i}格唯一可印对白：'+(json.dumps(panel['dialogue'],ensure_ascii=False) if panel.get('dialogue') else empty_text))
    return direction+'\n连续漫画执行约束：总页数不是本页格数。逐格落实当前页事件和台词、区域与先后顺序；只允许把本页描述转成适合MOSS的绘制稿。人物的年龄、发型和固定服装以locked_characters为准，分格若有不一致按角色表统一，原文明示的换装、回忆或时间跨度带来的年龄变化按本页剧情处理。角色特征不要串人。整本背景只为保持连贯，不新增未出场角色。\n版面与印字硬约束：\n'+'\n'.join(constraints)+'\n以上区域来自本页已保存分镜，须与用户点选的分格方式及每格shape结合，不能因bbox是矩形就退回普通矩形网格。斜切保持斜边，无框保持无边框，跨格场景保持同一环境线条连续，人物破框必须由人物轮廓跨过分格线，而不只是气泡跨线。破框跨的是内部分格线，不是整页边缘；人物手脚与所有对白必须完整保留在整页画布内。指定为通栏的格不能改成局部格，不能漏绘已经分配的区域；留白服务构图节奏，不无故空出大片未使用页面。角色手套、帽子等穿戴配件遵循角色参考与当前剧情，不能在同页凭空穿上或脱下。每格绘制稿的【文字内容】只填上述对白原句；人物名称、说、心想、旁白等归属标签属于非印刷说明，必须放在气泡说明中，禁止写在【文字内容】内，也禁止印进气泡。不要输出诸如“某角色说：……”或“人物名：……”的文字内容，直接输出引号内的原句。无对白格不新增旁白或气泡；但本格prompt明确指定的告示、卡片、信封、书单或纸面原文是场景内文字，必须逐字绘出，不能把没有对白误当成禁止这些原文。没有指定的纸面正文用不具可读字义的简洁笔迹或轻微虚化表示，不自编成段伪中文。全书明确选择无字漫画时才不绘任何文字；留白气泡模式不在气泡内印字。'

def page_prompt(project, page, width, height):
    panels=page['panels']; items=[]
    settings=project.get('comic_settings',{})
    layout=settings.get('🧩分格方式','规整网格')
    reading=settings.get('📖阅读方向','从左到右')
    if reading=='按风格自动':reading='从右到左' if settings.get('🎨漫画风格','').startswith('日式') else '从左到右'
    textmode=settings.get('💬文字方式','中文短对白')
    rows=math.ceil(len(panels)/2)
    present={cid for panel in panels for cid in panel.get('characters',[])}
    roles='; '.join(c['name']+': '+c['appearance'] for c in project['characters'] if c['id'] in present)
    for i,p in enumerate(panels):
        box=p.get('bbox')
        if box is None:
            row=i//2; col=i%2; wide=(i==len(panels)-1 and len(panels)%2==1)
            if reading=='从右到左':col=1-col
            box=[0.02+col*.49,.02+row*.96/rows,.98 if wide else .49+col*.49,.02+(row+1)*.96/rows-.015]
            if wide:box[0]=.02
            if layout=='竖向条漫' or reading=='从上到下':box=[.02,.02+i*.96/len(panels),.98,.02+(i+1)*.96/len(panels)-.015]
        if len(box)!=4 or not all(isinstance(v,(int,float)) for v in box) or not (0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1):
            raise ValueError(f'第{page["index"]}页第{i+1}格区域坐标无效。')
        x1,y1,x2,y2=box
        bbox=[round(y1*height-height/2),round(x1*width-width/2),round(y2*height-height/2),round(x2*width-width/2)]
        cast='; '.join(c['name']+': '+c['appearance'] for c in project['characters'] if c['id'] in p.get('characters',[]))
        shape=p.get('shape',layout)
        items.append({'label':'object','caption':f'PANEL {i+1}, {shape}. One coherent camera shot. {p["prompt"]}. Visible cast: {cast or "none"}. Do not add any other person, repeated portrait or unassigned accessory.','bbox':bbox})
        dialogue=p.get('dialogue','').strip()
        bubble=p.get('bubble',settings.get('🗨️气泡表现','按语气自动'))
        lettering='; '.join(settings.get(k,'') for k in ('🔤对白字形','✨强调字效','↕️文字排布'))
        if dialogue and textmode not in ('无字漫画','留白气泡后期加字'):
            items.append({'label':'text','text':dialogue,'caption':f'Inside PANEL {i+1}. Simplified Chinese, exact text only. {bubble}. {lettering}. Do not print character names, instructions or captions not provided in text.',
                          'bbox':[bbox[0]+12,bbox[1]+12,bbox[0]+round((y2-y1)*height*.23),bbox[3]-12]})
        elif textmode=='留白气泡后期加字':
            items.append({'label':'object','caption':f'Inside PANEL {i+1}, empty speech balloon, {bubble}, absolutely no text or placeholder.',
                          'bbox':[bbox[0]+12,bbox[1]+12,bbox[0]+round((y2-y1)*height*.23),bbox[3]-12]})
    summary=f'{project["style"]}. {project.get("render_rules","")}\n<|background_setting|>{page.get("summary","")}<|/background_setting|>\n<|layout|>A complete comic page, exactly {len(panels)} panels. 阅读方向：{reading}. 分格：{layout}.<|/layout|>\n<|character_list|>{roles}<|/character_list|> Maintain distinct character designs. Only text fields contain printable lettering; all other instructions are invisible.'
    if textmode=='无字漫画':summary+=' Wordless comic. No speech bubbles, captions, sound effects, signs or lettering anywhere.'
    if textmode=='留白气泡后期加字':summary+=' Empty bubbles only. Absolutely no visible lettering or placeholders.'
    if page.get('prompt'):
        summary+=' '+page['prompt']
    return json.dumps({'summary':{'caption':summary,'canvas':'multi_panel'},'items':items,'bbox_coord_space':'abs_centralized','bbox_format':'yxyx'},ensure_ascii=False)

def commit_ai_review(key,index,stamp,result):
    with LOCK:
        data=load(key);page=data['pages'][index]
        if review_stamp(data,page)!=stamp:raise ValueError('校稿期间页面或角色参考已变化，检查结果未覆盖当前版本')
        record={**result,'id':uuid.uuid4().hex,'stamp':stamp,'at':time.time()}
        page.setdefault('review_history',[]).append(record);page['ai_review']=record
        write(key,data)


class DapaoMangaPage(io.ComfyNode):
    store = staticmethod(load)
    review_stamp = staticmethod(review_stamp)
    validate_review = staticmethod(validate_review)
    commit_ai_review = staticmethod(commit_ai_review)
    image_path = staticmethod(image_path)
    page_assets = staticmethod(page_assets)
    write = staticmethod(write)
    source_text = staticmethod(source_text)
    snapshot = staticmethod(snapshot)
    remember_render_state = staticmethod(remember_render_state)
    is_paused = staticmethod(lambda key: bool(ACTIVE.get(key,{}).get('stop')))
    capture_references = staticmethod(capture_references)
    load_reference = staticmethod(load_tensor)
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id='DapaoMangaPage',display_name='连续漫画·页面与角色@炮老师的小课堂',category='大炮工具箱/连续漫画',inputs=[
            io.String.Input('project',display_name='作品编号',force_input=True),
            io.Combo.Input('kind',display_name='生成内容',options=['漫画页','角色设定']),
            io.Int.Input('page',display_name='页码／角色序号',default=1,min=1,max=1000000),
            io.Int.Input('width',display_name='宽度',default=1280,min=256,max=8192,step=32),
            io.Int.Input('height',display_name='高度',default=1920,min=256,max=8192,step=32),
            io.Boolean.Input('use_reference',display_name='使用已锁定角色参考',default=True),
            io.Int.Input('region_panel',display_name='仅替换第几格（0整页）',default=0,min=0,max=100,optional=True,advanced=True),
            io.String.Input('region_box',display_name='实际替换区域',default='',optional=True,advanced=True),
            io.String.Input('region_polygon',display_name='精确多边形选区',default='',optional=True,advanced=True),
            io.String.Input('region_request',display_name='选区修改要求（留空按整格重绘）',default='',multiline=True,optional=True,advanced=True),
        ],outputs=[io.String.Output(display_name='本页导演需求'),io.Int.Output(display_name='固定种子'),io.String.Output(display_name='保存票据'),io.Image.Output(display_name='参考图1'),io.Boolean.Output(display_name='角色设定直通'),*[io.Image.Output(display_name=f'参考图{i}') for i in range(2,7)],io.Boolean.Output(display_name='整页一致性核对')])
    @classmethod
    def fingerprint_inputs(cls, **kwargs): return float('nan')
    @classmethod
    def execute(cls,project,kind,page,width,height,use_reference,region_panel=0,region_box='',region_request='',region_polygon=''):
        data=load(project)
        if not data or data.get('status')!='ready': raise ValueError('请先完成小说分析与拆页。')
        collection='characters' if kind=='角色设定' else 'pages'
        if page<1 or page>len(data[collection]): raise ValueError(f'序号超出范围：当前共{len(data[collection])}项。')
        item=data[collection][page-1]
        if collection=='characters':
            prompt=item.get('design_prompt') or f'Character design sheet. {data["comic_settings"].get("🎨漫画风格","")}. {item["appearance"]}. One full body front view and one face portrait on white paper, no panels, no scene, no lettering.'
            prompt+=' Exactly two depictions of the same character on one clean white sheet: one complete head-to-toe standing figure on the left, and exactly one complete face portrait on the right. Leave blank white space elsewhere. No third depiction, repeated portrait, cropped additional head, inset panel, labels or text.'
            if data.get('comic_settings',{}).get('🌈色彩') in ('黑白网点','黑白摄影','黑白加单一强调色'):
                prompt+=' Strictly monochrome black, white and neutral gray only. Translate all hair, skin and clothing colors to grayscale. No yellow, red, brown, sepia, tinted paper or colored accents.'
        else:
            prompt=single_page_direction(data,item)
        refs={i:torch.zeros((1,1,1,3),dtype=torch.float32) for i in range(1,7)}
        prefix='[DAPAO_COMIC_REFERENCES_V1]';continuity_reference=None;omitted_references=[]
        if collection=='pages' and prompt.startswith(prefix):
            first,body=prompt.split('\n',1);plan=json.loads(first[len(prefix):])
            panels=[item['panels'][region_panel-1]] if 0<region_panel<=len(item['panels']) else item['panels']
            plan,omitted_references=scoped_reference_plan(data,plan,panels)
            body=re.sub(r'^(?:📎参考[2-6]用途|🏷️参考[2-6]称呼)：.*$','',body,flags=re.M)
            body+='\n本次仅应用参考头中列出的参考图和用途。其他历史参考资料不表示本页出场；画风图只取媒介、线条、上色，不照搬其天气、场所和人物。实际地点、天气和道具状态服从当前分格。'
            for slot in plan['slots']:
                desc=data.get('reference_inputs',{}).get('reference_'+str(slot['slot']))
                if desc:refs[slot['slot']]=load_tensor(desc)
                else:raise ValueError('原始参考图未保存，请使用新作品重新规划。')
                if slot['role']!='画风' and data.get('comic_settings',{}).get('🌈色彩') in ('黑白网点','黑白摄影'):refs[slot['slot']]=neutral_gray(refs[slot['slot']])
            if use_reference and plan['mode']!='纯文字':
                present={c for p in panels for c in p.get('characters',[])}
                used={s['slot'] for s in plan['slots']}
                names={s['name'] for s in plan['slots'] if s['role']=='角色'}
                attached=[data.get('reference_inputs',{}).get('reference_'+str(s['slot'])) for s in plan['slots']]
                for c in data['characters']:
                    if c['id'] not in present or not c.get('reference') or c['name'] in names or c['reference'] in attached:continue
                    available=next((i for i in range(2,7) if i not in used),None)
                    if available is None:break
                    refs[available]=load_tensor(c['reference']);used.add(available)
                    if data.get('comic_settings',{}).get('🌈色彩') in ('黑白网点','黑白摄影'):refs[available]=neutral_gray(refs[available])
                    plan['slots'].append({'slot':available,'role':'角色','name':c['name']})
                assets=visible_assets(data,panels)
                wanted={a['name']:a for a in assets}
                candidates=[]
                for previous in data['pages'][:page-1]:
                    if not previous.get('output') or previous.get('rendered_rev')!=previous.get('rev',0):continue
                    old_assets=page_assets(data,previous)
                    ticket=next((h.get('ticket',{}) for h in reversed(previous.get('history',[])) if previous['output'] in h.get('files',[])),{})
                    if ticket.get('asset_signature')!=asset_signature(old_assets):continue
                    # Summaries may mention a future destination or an off-screen
                    # object. Only actual panel drawing prompts qualify as visual evidence.
                    shown_assets=visible_assets(data,previous['panels'])
                    shared=[a for a in shown_assets if a['name'] in wanted and a==wanted[a['name']]]
                    if shared:candidates.append((sum(3 if a['kind']=='道具' else 1 for a in shared),previous,shared))
                available=next((i for i in range(2,7) if i not in used),None)
                if candidates and available:
                    # A recently completed prop state is more relevant than an
                    # older page that merely mentions more matching assets.
                    _,previous,shared=max(candidates,key=lambda v:(any(a['kind']=='道具' for a in v[2]),v[1]['index'],v[0]))
                    refs[available]=load_tensor(previous['output']);used.add(available)
                    role='道具' if any(a['kind']=='道具' for a in shared) else '场景'
                    plan['slots'].append({'slot':available,'role':role,'name':'、'.join(a['name'] for a in shared)+'（仅固定外形，不复制人物动作布局）'})
                    continuity_reference={'page':previous['index'],'image':previous['output'],'assets':[a['name'] for a in shared]}
                if plan['slots']:plan['mode']='强参考'
            if not plan['slots']:plan['mode']='纯文字'
            if data.get('comic_settings',{}).get('🌈色彩')=='黑白加单一强调色':
                for slot in plan['slots']:
                    if slot['role']!='画风':refs[slot['slot']]=neutral_gray(refs[slot['slot']])
                body+='\n单一强调色：人物/道具/场景参考只继承身份与结构，已转成灰阶避免参考自带颜色污染。本页只有用户或分格明确指定的强调色对象可以着色，其余皮肤、衣物、金属、竹叶和环境一律中性黑白灰。角色原设定的固有衣色不代表本页必须画成彩色；用户明确以衣服为强调色对象时才着色。强调色对象不出场时，该格为全灰阶。'
            prompt=prefix+json.dumps(plan,ensure_ascii=False,separators=(',',':'))+'\n'+body
        t={'project':project,'collection':collection,'index':page-1,'item_id':item['id'],'rev':item.get('rev',0),'seed':item['seed'],'prompt':prompt,'width':width,'height':height}
        if collection=='pages':t.update(asset_signature=asset_signature(page_assets(data,item)),continuity_reference=continuity_reference,omitted_references=omitted_references)
        if region_panel:
            if collection!='pages' or not 1<=region_panel<=len(item['panels']):raise ValueError('请选择有效的漫画分格。')
            if not item.get('output'):raise ValueError('请先生成整页，再进行区域替换。')
            if item.get('whole_page_dirty') or set(item.get('dirty_panels',[]))-{region_panel-1}:raise ValueError('其他分格或全页设置也已修改，请先整页重绘，再单独修这一格。')
            if item.get('rendered_rev')!=item.get('rev',0) and not item.get('dirty_panels'):raise ValueError('此旧版本缺少修改范围记录，请先整页重绘一次。')
            polygon=validate_polygon(json.loads(region_polygon)) if region_polygon else None
            box=polygon_box(polygon) if polygon else (json.loads(region_box) if region_box else item['panels'][region_panel-1].get('bbox'))
            if not isinstance(box,list) or len(box)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in box) or not 0<=box[0]<box[2]<=1 or not 0<=box[1]<box[3]<=1:raise ValueError('替换区域应为画面内的有效矩形。')
            planned=item['panels'][region_panel-1].get('bbox',[0,0,1,1])
            mapped=item.get('region_map',{})
            mapped_box=mapped.get('boxes',{}).get(item['panels'][region_panel-1]['id'])
            if mapped_box and mapped.get('image_sha256')==hashlib.sha256(image_path(item['output']).read_bytes()).hexdigest() and all(abs(a-b)<.002 for a,b in zip(box,mapped_box)):planned=mapped_box
            custom_box=any(abs(a-b)>.015 for a,b in zip(box,planned))
            if custom_box and not region_request.strip():raise ValueError('手动框选局部对象后，请填写选区修改要求，例如只改气泡中的错字；整格重绘可使用该格默认范围。')
            base=image_path(item['output'])
            t['region']={'panel':region_panel,'box':box,'base':item['output'],'base_sha256':hashlib.sha256(base.read_bytes()).hexdigest(),'request':region_request.strip()}
            t['region']['custom_box']=custom_box
            if polygon:t['region']['polygon']=polygon
            if custom_box and prompt.startswith(prefix):
                head,remaining=prompt.split('\n',1);local_plan=json.loads(head[len(prefix):]);used={v['slot'] for v in local_plan['slots']}
                available=next((i for i in range(2,7) if i not in used),None)
                if available:
                    original=load_tensor(item['output']);oh,ow=original.shape[1:3]
                    x1,y1,x2,y2=[round(v*n) for v,n in zip(box,(ow,oh,ow,oh))];margin=max(96,round(min(x2-x1,y2-y1)*.5))
                    context=[max(0,x1-margin),max(0,y1-margin),min(ow,x2+margin),min(oh,y2+margin)]
                    refs[available]=original[:,context[1]:context[3],context[0]:context[2],:]
                    local_plan['slots'].append({'slot':available,'role':'场景','name':'当前待修局部原图：只继承原手臂连接、背景与格线，不新增主体'})
                    local_plan['mode']='强参考';prompt=prefix+json.dumps(local_plan,ensure_ascii=False,separators=(',',':'))+'\n'+remaining
                    t['region']['context_reference']={'slot':available,'pixel_box':context,'purpose':'preserve local geometry and seam continuity'}
            reference_header=prompt.split('\n',1)[0]+'\n' if prompt.startswith(prefix) else ''
            prompt=reference_header+'局部精修绘制稿。只画一个连续场景，不排整页，不参考其他格数与布局，不添加内部分格线。保持参考图指定的画风与角色。\n'+region_prompt(data,item,region_panel-1,region_request,preserve_geometry=custom_box);t['prompt']=prompt
        ticket=json.dumps(t,ensure_ascii=False)
        return io.NodeOutput(prompt,item['seed'],ticket,refs[1],collection=='characters',*[refs[i] for i in range(2,7)],collection=='pages' and not bool(region_panel))

class DapaoMangaRegionLatent(io.ComfyNode):
    """Keep the adopted page as context; only the selected box receives noise."""
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id='DapaoMangaRegionLatent',display_name='连续漫画·原图区域约束@炮老师的小课堂',category='大炮工具箱/连续漫画',
            inputs=[io.Latent.Input('empty_latent'),io.Vae.Input('vae'),io.String.Input('ticket',force_input=True),
                io.Int.Input('max_input_long_edge',display_name='底图长边上限',default=2048,min=512,max=8192,step=32)],
            outputs=[io.Latent.Output(display_name='整页／局部潜空间'),io.String.Output(display_name='保存票据')])
    @classmethod
    def execute(cls,empty_latent,vae,ticket,max_input_long_edge=2048):
        t=json.loads(ticket)
        if not t.get('region'):return io.NodeOutput(empty_latent,ticket)
        r=t['region'];path=image_path(r['base'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=r['base_sha256']:raise ValueError('底图文件已变化，请重新选择区域。')
        with Image.open(path) as original:
            base=original.convert('RGB');w,h=base.size
            selection_mask=polygon_mask((w,h),r['polygon']) if r.get('polygon') else None
            box=[int(round(v*s)) for v,s in zip(r['box'],(w,h,w,h))]
            margin=max(96,round(min(box[2]-box[0],box[3]-box[1])*.5)) if r.get('custom_box') else 0
            context=[max(0,box[0]-margin),max(0,box[1]-margin),min(w,box[2]+margin),min(h,box[3]+margin)]
            base=base.crop(context);w,h=base.size
            # Whole-panel redraw uses the exact panel canvas, so newly composed
            # text and people cannot be cropped away with neighbouring context.
            # Custom small repairs retain context for local connections.
            scale=min(max_input_long_edge,max(512,t['width']))/max(w,h)
            # Flux2 uses 16-pixel latent cells; pad rather than distort the page.
            rw,rh=max(16,round(w*scale)),max(16,round(h*scale))
            if (rw,rh)!=(w,h):base=base.resize((rw,rh),Image.Resampling.LANCZOS)
            pw,ph=math.ceil(rw/16)*16,math.ceil(rh/16)*16
            arr=np.pad(np.asarray(base),((0,ph-rh),(0,pw-rw),(0,0)),mode='edge').copy()
        pixels=torch.from_numpy(arr.astype(np.float32)/255.0).unsqueeze(0)
        mask=torch.zeros((1,ph,pw),dtype=torch.float32)
        left,top,right,bottom=[round((v-c)*scale) for v,c in zip(box,(context[0],context[1],context[0],context[1]))]
        if right-left<8 or bottom-top<8:raise ValueError('缩放后的区域太小，请提高底图长边上限或扩大选区。')
        if selection_mask is not None:
            selected=selection_mask.crop(context).resize((rw,rh),Image.Resampling.NEAREST)
            mask=torch.from_numpy(np.pad(np.asarray(selected,dtype=np.float32)/255.0,((0,ph-rh),(0,pw-rw)),mode='constant').copy()).unsqueeze(0)
        else:mask[:,top:bottom,left:right]=1
        latent=nodes.VAEEncode().encode(vae,pixels)[0]
        latent=nodes.SetLatentNoiseMask().set_mask(latent,mask)[0]
        r.update(context_method='original-panel-context-masked-latent' if r.get('custom_box') else 'whole-panel-crop-masked-latent',context_box=context,encoded_size=[pw,ph],content_size=[rw,rh])
        return io.NodeOutput(latent,json.dumps(t,ensure_ascii=False))

class DapaoMangaSave(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id='DapaoMangaSave',display_name='连续漫画·保存与进度@炮老师的小课堂',category='大炮工具箱/连续漫画',is_output_node=True,
            inputs=[io.Image.Input('images'),io.String.Input('ticket',force_input=True),io.String.Input('final_prompt',force_input=True,optional=True),io.String.Input('continuity_notes',force_input=True,optional=True)],outputs=[])
    @classmethod
    def execute(cls,images,ticket,final_prompt='',continuity_notes=''):
        t=json.loads(ticket); key=t['project']; project_path(key)
        t['final_prompt']=final_prompt
        t['renderer']='original-pro-comic-director'
        state_objects=None
        if continuity_notes and t['collection']=='pages' and not t.get('region'):
            notes=json.loads(continuity_notes);state_objects=notes.get('object_states')
            if not isinstance(state_objects,dict) or len(state_objects)>80 or any(not isinstance(k,str) or not 1<=len(k)<=120 or not isinstance(v,str) or not 1<=len(v)<=1500 for k,v in state_objects.items()):
                raise ValueError('物件状态记录无效，本次未覆盖页面。')
            t['continuity_audit']=notes
        with LOCK:
            data=load(key); item=data[t['collection']][t['index']]
            if data.get('comic_settings',{}).get('🌈色彩') in ('黑白网点','黑白摄影') or (t['collection']=='characters' and data.get('comic_settings',{}).get('🌈色彩')=='黑白加单一强调色'):
                images=neutral_gray(images)
                t['color_normalization']='按明确黑白方案保存为中性灰阶；单一强调色模式的角色参考仅锁身份，具体强调色在漫画页按指定对象表达；强参考画风不覆盖'
            accent=explicit_accent(data)
            if t['collection']=='pages' and accent:
                images=enforce_accent(images,accent);t['spot_color_normalization']={'accent':accent,'method':'explicit narrow hue band; other hues neutral gray','semantic_object_check':'requires visual review'}
            if item['id']!=t['item_id'] or item.get('rev',0)!=t['rev']:
                raise ValueError('生成期间这一页已被编辑，本次结果未覆盖当前版本，请检查后重跑。')
            if t.get('region') and item.get('output')!=t['region']['base']:raise ValueError('底图已变化，本次区域结果未覆盖，请重新选择。')
            t['page_snapshot']={k:copy.deepcopy(item[k]) for k in ('title','summary','prompt','panels','seed') if k in item}
            prefix=f'manga_series/{key}/{t["collection"]}/{t["item_id"]}_r{t["rev"]}'
            result=nodes.SaveImage().save_images(images,filename_prefix=prefix,prompt={'manga':t})
            files=result['ui']['images']
            if t.get('region'):
                from PIL.PngImagePlugin import PngInfo
                r=t['region'];base_path=image_path(r['base'])
                if hashlib.sha256(base_path.read_bytes()).hexdigest()!=r['base_sha256']:raise ValueError('底图文件已发生变化，区域结果未采用。')
                with Image.open(base_path) as original:
                    base=original.convert('RGB');w,h=base.size
                    box=[int(round(r['box'][0]*w)),int(round(r['box'][1]*h)),int(round(r['box'][2]*w)),int(round(r['box'][3]*h))]
                    if box[2]-box[0]<8 or box[3]-box[1]<8:raise ValueError('区域太小，请框选至少8×8像素。')
                    for f in files:
                        path=image_path(f)
                        with Image.open(path) as generated:
                            candidate=generated.convert('RGB')
                            if r.get('encoded_size'):
                                if list(candidate.size)!=r['encoded_size']:raise ValueError('区域生成尺寸与底图编码记录不符，结果未采用。')
                                candidate=candidate.crop((0,0,*r['content_size']))
                                if r.get('context_box'):
                                    cx1,cy1,cx2,cy2=r['context_box'];candidate=candidate.resize((cx2-cx1,cy2-cy1),Image.Resampling.LANCZOS)
                                    patch=candidate.crop((box[0]-cx1,box[1]-cy1,box[2]-cx1,box[3]-cy1))
                                else:
                                    if candidate.size!=base.size:candidate=candidate.resize(base.size,Image.Resampling.LANCZOS)
                                    patch=candidate.crop(box)
                            elif candidate.size!=base.size:raise ValueError('候选图尺寸与底图不同，请保持原画布尺寸。')
                            else:patch=candidate.crop(box)
                            merged=base.copy()
                            selection_mask=polygon_mask(base.size,r['polygon']).crop(box) if r.get('polygon') else None
                            merged.paste(patch,(box[0],box[1]),selection_mask)
                            meta=PngInfo()
                            for k,v in generated.info.items():
                                if isinstance(v,str):meta.add_text(k,v)
                        merged.save(path,pnginfo=meta)
                    r['pixel_box']=box;r['outside_pixels_preserved']=True
                mapped=item.get('region_map',{})
                if mapped.get('image_sha256')==r['base_sha256']:
                    mapped['image_sha256']=hashlib.sha256(image_path(files[0]).read_bytes()).hexdigest();mapped['updated_at']=time.time();r['calibrated_regions_preserved']=True
            item.setdefault('history',[]).append({'at':time.time(),'files':files,'ticket':t})
            item['output']=files[0];item['rendered_rev']=t['rev'];item['status']='done'
            if state_objects is not None:
                inherited=carried_object_states(data,item)['objects']
                item['continuity_state']={'objects':{**inherited,**state_objects},'basis':object_state_basis(data,item['index']),'source_image':files[0],'at':time.time()}
            item.pop('dirty_panels',None);item.pop('whole_page_dirty',None)
            if t['collection']=='characters' and not item.get('reference'):item['reference']=files[0]
            write(key,data)
        return io.NodeOutput(ui=result['ui'])

def ancestors(graph, targets):
    result={}
    def add(k):
        if k in result:return
        result[k]=copy.deepcopy(graph[k])
        for value in graph[k]['inputs'].values():
            if isinstance(value,list) and len(value)==2 and isinstance(value[0],str) and value[0] in graph:add(value[0])
    for target in targets:add(str(target))
    return result

async def submit(graph, targets, client_id):
    graph=ancestors(graph,targets); pid=str(uuid.uuid4())
    valid=await execution.validate_prompt(pid,graph,targets)
    if not valid[0]:
        detail=valid[1].get('details') or valid[1].get('message') or str(valid[1])
        raise ValueError('工作流参数校验未通过：'+detail)
    server=PromptServer.instance;number=server.number;server.number+=1
    server.prompt_queue.put((number,pid,graph,{'client_id':client_id,'create_time':int(time.time()*1000)},valid[2],{}))
    return pid

def save_job(key,job):
    p=project_path(key);p.mkdir(parents=True,exist_ok=True)
    f=p/'job.json';tmp=p/'job.tmp';tmp.write_text(json.dumps(job,ensure_ascii=False,indent=2),'utf-8');tmp.replace(f)

async def wait_prompt(key,job,pid):
    job['prompt_id']=pid;save_job(key,job)
    while True:
        h=PromptServer.instance.prompt_queue.get_history(pid)
        if pid in h:
            row=h[pid]
            if row['status']['status_str']!='success':
                errors=[m[1] for m in row['status'].get('messages',[]) if m[0]=='execution_error']
                detail=errors[-1] if errors else {}
                raise RuntimeError(f'{detail.get("node_type","ComfyUI")}：{detail.get("exception_message","任务未完成，请查看执行历史。").strip()}')
            return row
        await asyncio.sleep(1)

async def run_job(key,body,job):
    try:
        graph=body['graph']; planner=next(k for k,v in graph.items() if v['class_type']=='DapaoMangaPlanner')
        page_node=next(k for k,v in graph.items() if v['class_type']=='DapaoMangaPage')
        save_node=next(k for k,v in graph.items() if v['class_type']=='DapaoMangaSave')
        plan_inputs=graph[planner]['inputs'];plan_inputs['project_id']=key
        if plan_inputs.get('novel_chapters') is None:plan_inputs['novel_chapters']=3
        operation=body.get('operation','generate'); client=body.get('client_id','')
        ratio=next((n['inputs'] for n in graph.values() if n['class_type']=='GoohaiRatioAndResolution'),None)
        size_keys=('比例','模式','固定边像素','百万像素','长边最小','长边最大','自定宽度','自定高度','倍数取整')
        render_settings={k:ratio[k] for k in size_keys if k in ratio} if ratio else None
        existing=load(key)
        if operation in ('plan','generate') and existing and existing.get('render_settings') and render_settings!=existing['render_settings']:
            raise ValueError('本书画幅已锁定，请恢复该作品的出图尺寸；新画幅请新建作品，避免同一本页面尺寸混用。')

        if operation=='novel':
            plan_inputs.update(operation='创意扩写成小说',novel_chapters=int(body.get('chapters',3)),source_file='')
            job['phase']='正在创作小说正文';save_job(key,job)
            await wait_prompt(key,job,await submit(graph,[planner],client))
        elif operation=='review':
            data=load(key)
            if not data or data.get('status')!='ready':raise ValueError('请先完成拆页和出图')
            requested=int(body.get('page',0))
            indices=[requested-1] if requested else [i for i,p in enumerate(data['pages']) if needs_ai_review(data,p)]
            if requested and not 1<=requested<=len(data['pages']):raise ValueError('校稿页码超出范围')
            job['total']=len(indices)
            for i in indices:
                if job.get('stop'):break
                plan_inputs.update(operation='检查成图',refine_page=i+1,request_id=str(uuid.uuid4()))
                job['phase']=f'正在检查第{i+1}页：人物、道具、对白与前页衔接';save_job(key,job)
                await wait_prompt(key,job,await submit(graph,[planner],client))
                job['completed'].append(i+1);save_job(key,job)
        elif operation=='refine':
            plan_inputs.update(operation='精修分格',refine_page=int(body['page']),refine_panel=int(body['panel']),refine_request=body['instruction'],request_id=str(uuid.uuid4()))
            job['phase']='正在精修分格';save_job(key,job)
            await wait_prompt(key,job,await submit(graph,[planner],client))
        else:
            prior=load(key)
            if prior and prior.get('status')=='novel_ready':
                for n in graph.values():
                    if n['class_type']=='DapaoComicOptions':n['inputs']['🛠️创作模式']='忠实整理'
            plan_inputs['operation']='续用或自动规划'
            job['phase']='正在分析与拆页';save_job(key,job)
            await wait_prompt(key,job,await submit(graph,[planner],client))
            if job.get('stop'):
                job['status']='stopped';job['phase']='已暂停，分析片段与已生成页面已保存'
                return
            if operation!='plan':
                data=load(key);kind=body.get('kind','漫画页');collection='characters' if kind=='角色设定' else 'pages'
                mode=body.get('mode','next');start=int(body.get('start',1));count=int(body.get('count',1))
                if start<1 or count<1:raise ValueError('起始序号与本次数量必须大于0。')
                if body.get('region_panel') and (collection!='pages' or mode!='range' or count!=1):raise ValueError('区域替换只能指定一页的一块区域，请使用指定范围且数量为1。')
                if mode=='all':indices=list(range(len(data[collection])))
                elif mode=='range':indices=list(range(start-1,min(len(data[collection]),start-1+count)))
                elif mode=='next':indices=[i for i,p in enumerate(data[collection]) if p.get('rendered_rev')!=p.get('rev',0)][:count]
                else:raise ValueError('未知生成范围。')
                requested_indices=set(indices)
                if not body.get('rerender',False):indices=[i for i in indices if data[collection][i].get('rendered_rev')!=data[collection][i].get('rev',0)]
                job['total']=len(indices);save_job(key,job)
                if indices and collection=='pages' and body.get('prepare_characters',True) and not body.get('region_panel') and data.get('comic_settings',{}).get('🧲参考模式')!='纯文字':
                    for cindex,character in enumerate(data['characters']):
                        if character.get('reference'):continue
                        if job.get('stop'):break
                        plan_inputs.update(operation='角色设定准备',refine_page=cindex+1)
                        job['phase']=f'自动准备角色 {cindex+1}/{len(data["characters"])}：{character["name"]}';save_job(key,job)
                        await wait_prompt(key,job,await submit(graph,[planner],client))
                        if job.get('stop'):break
                        plan_inputs['operation']='续用或自动规划'
                        graph[page_node]['inputs'].update(kind='角色设定',page=cindex+1,region_panel=0,region_box='')
                        await wait_prompt(key,job,await submit(graph,[save_node],client))
                        job.setdefault('characters_completed',[]).append(cindex+1);save_job(key,job)
                    plan_inputs['operation']='续用或自动规划'
                async def check_page(i):
                    plan_inputs.update(operation='检查成图',refine_page=i+1,request_id=str(uuid.uuid4()))
                    job['phase']=f'正在校稿第{i+1}页';save_job(key,job)
                    await wait_prompt(key,job,await submit(graph,[planner],client))
                    plan_inputs['operation']='续用或自动规划'
                    job.setdefault('reviewed',[]).append(i+1)
                    checked=load(key);q=quality_state(checked,checked['pages'][i])
                    if body.get('pause_on_issue') and q['state']=='needs_changes':job['stop']=True;job['quality_pause_page']=i+1
                    save_job(key,job)
                if collection=='pages' and body.get('auto_review'):
                    # A targeted redraw must not first audit every old page in a book.
                    # Resume-next also recovers the latest completed image whose audit failed.
                    review_scope=requested_indices
                    if mode=='next':
                        current=[ri for ri,rp in enumerate(data['pages']) if rp.get('output') and rp.get('rendered_rev')==rp.get('rev',0)]
                        review_scope={current[-1]} if current else set()
                    for ri,rp in enumerate(data['pages']):
                        if job.get('stop'):break
                        if ri in review_scope and ri not in indices and needs_ai_review(data,rp):await check_page(ri)
                for i in indices:
                    if job.get('stop'):break
                    if collection=='characters':
                        plan_inputs.update(operation='角色设定准备',refine_page=i+1)
                        job['phase']=f'正在准备角色 {i+1} 的绘制稿';save_job(key,job)
                        await wait_prompt(key,job,await submit(graph,[planner],client))
                        plan_inputs['operation']='续用或自动规划'
                    graph[page_node]['inputs'].update(kind=kind,page=i+1,region_panel=int(body.get('region_panel',0)),region_box=json.dumps(body['region_box']) if body.get('region_box') else '',region_request=str(body.get('region_request','')),region_polygon=json.dumps(body['region_polygon']) if body.get('region_polygon') else '')
                    if body.get('region_panel') and 'region_denoise' in body:
                        strength=float(body['region_denoise'])
                        if not math.isfinite(strength) or not .1<=strength<=1:raise ValueError('局部改动强度应在0.1到1之间。')
                        for sampler in graph.values():
                            if sampler['class_type']=='KSampler':sampler['inputs']['denoise']=strength
                        job['region_denoise']=strength
                    job['phase']=f'正在生成{kind} {i+1}';save_job(key,job)
                    await wait_prompt(key,job,await submit(graph,[save_node],client))
                    job['completed'].append(i+1);save_job(key,job)
                    if collection=='pages' and body.get('auto_review'):await check_page(i)
                if body.get('export_formats') and not job.get('stop'):
                    job['phase']='正在打包整本漫画';save_job(key,job)
                    job['export']=await asyncio.to_thread(export_project,key,body['export_formats'],False)
        job['status']='stopped' if job.get('stop') else 'done';job['phase']='已暂停' if job.get('stop') else '已完成'
    except Exception as error:
        job['status']='error';job['error']=str(error);job['phase']='任务停止，请查看错误'
    finally:
        with LOCK:
            saved=load(key)
            if saved and not saved.get('render_settings') and saved.get('created_at',0)>=job.get('started',0) and locals().get('render_settings'):
                saved['render_settings']=render_settings;write(key,saved)
        save_job(key,job);ACTIVE.pop(key,None)

routes=PromptServer.instance.routes

@routes.get('/dapao/manga/project/{key}')
async def get_project(request):
    try:
        key=request.match_info['key'];data=load(key)
        jobfile=project_path(key)/'job.json';job=json.loads(jobfile.read_text('utf-8')) if jobfile.exists() else None
        if job and job['status']=='running' and key not in ACTIVE:
            job['status']='interrupted';job['phase']='服务已重启；已保存页面保留，请继续未完成页'
        if data:annotate_quality(data,image_path)
        return web.json_response({'project':data,'job':job})
    except (ValueError,OSError) as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/start')
async def start(request):
    try:
        body=await request.json();key=body['project'];project_path(key)
        if ACTIVE:raise ValueError('已有连续漫画任务在运行，请完成或暂停后再提交。')
        job={'id':uuid.uuid4().hex,'status':'running','phase':'准备中','started':time.time(),'completed':[],'total':0}
        ACTIVE[key]=job;save_job(key,job);asyncio.create_task(run_job(key,body,job))
        return web.json_response(job)
    except (ValueError,KeyError) as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/stop')
async def stop(request):
    body=await request.json();key=body['project']
    if key in ACTIVE:ACTIVE[key]['stop']=True;save_job(key,ACTIVE[key])
    return web.json_response({'ok':True,'message':'当前页完成后暂停'})

@routes.post('/dapao/manga/edit')
async def edit(request):
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请在当前任务完成或暂停后编辑。')
        with LOCK:
            data=load(key)
            if data is None:raise ValueError('作品不存在。')
            collection=body.get('collection','pages')
            if collection not in ('pages','characters','visual_bible'):raise ValueError('未知编辑对象。')
            index=int(body['index']);item=data[collection][index]
            if int(body['rev'])!=item.get('rev',0):raise ValueError('页面已更新，请重新打开后再保存。')
            patch=body['patch'];allowed=('appearance','aliases') if collection=='visual_bible' else (('title','summary','prompt','panels','seed') if collection=='pages' else ('name','appearance','seed','reference'))
            if any(k not in allowed for k in patch):raise ValueError('包含不支持编辑的字段。')
            if collection=='visual_bible' and (not isinstance(patch.get('appearance'),str) or not patch['appearance'].strip() or len(patch['appearance'])>3000):raise ValueError('请输入1到3000字的固定外观说明。')
            if 'aliases' in patch and (not isinstance(patch['aliases'],list) or len(patch['aliases'])>30 or any(not isinstance(a,str) or not a.strip() or len(a)>80 for a in patch['aliases'])):raise ValueError('关联名称最多30个，每个1到80字。')
            affected_assets={p['id'] for p in data['pages'] if item in page_assets(data,p)} if collection=='visual_bible' else set()
            if 'panels' in patch:
                if not patch['panels'] or not all(isinstance(p,dict) and str(p.get('prompt','')).strip() for p in patch['panels']):raise ValueError('每一格都需要画面提示词。')
                candidate={**item,'panels':patch['panels']}
                page_prompt(data,candidate,1280,1920)
            if 'seed' in patch and (not isinstance(patch['seed'],int) or not 0<=patch['seed']<2**53):raise ValueError('种子应为0到2^53之间的整数。')
            if patch.get('reference'):image_path(patch['reference'])
            reference_only=collection=='characters' and set(patch)=={'reference'}
            adopting_current=reference_only and patch['reference']==item.get('output')
            if all(item.get(k)==v for k,v in patch.items()) and not (adopting_current and item.get('rendered_rev')!=item.get('rev',0)):return web.json_response({'project':annotate_quality(data,image_path)})
            remember_render_state(item)
            snapshot(key,data,'edit')
            if collection=='pages':
                changed={i for i,(a,b) in enumerate(zip(item.get('panels',[]),patch.get('panels',item.get('panels',[])))) if a!=b}
                item['dirty_panels']=sorted(set(item.get('dirty_panels',[]))|changed)
                layout_changed=any(a.get('bbox')!=b.get('bbox') or a.get('shape')!=b.get('shape') for a,b in zip(item.get('panels',[]),patch.get('panels',item.get('panels',[]))))
                if layout_changed or ('panels' in patch and len(patch['panels'])!=len(item['panels'])) or any(k in patch and patch[k]!=item.get(k) for k in ('summary','prompt','seed')):item['whole_page_dirty']=True
            current_render=item.get('rendered_rev')==item.get('rev',0)
            current_design=item.get('design_rev')==item.get('rev',0)
            item.update(patch);item['rev']=item.get('rev',0)+1;item['status']='edited'
            if reference_only:
                if current_render or adopting_current:item['rendered_rev']=item['rev'];item['status']='done'
                if current_design:item['design_rev']=item['rev']
                if adopting_current:item['reference_adopted_at']=time.time()
            if collection=='characters':
                for page in data['pages']:
                    if any(item['id'] in panel.get('characters',[]) for panel in page['panels']):page['rev']=page.get('rev',0)+1;page['status']='edited';page['whole_page_dirty']=True
            if collection=='visual_bible':
                for page in data['pages']:
                    if page['id'] in affected_assets or item in page_assets(data,page):page['rev']=page.get('rev',0)+1;page['status']='edited';page['whole_page_dirty']=True
            write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path)})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/upload')
async def upload(request):
    try:
        reader=await request.multipart();part=await reader.next()
        if not part or not part.filename:raise ValueError('请选择小说文件。')
        ext=Path(part.filename).suffix.lower()
        if ext not in ('.txt','.md','.docx','.epub'):raise ValueError('支持 TXT、MD、DOCX、EPUB。')
        p=Path(folder_paths.get_input_directory())/'manga_series';p.mkdir(exist_ok=True)
        target=p/(uuid.uuid4().hex+ext);size=0
        with target.open('xb') as f:
            while chunk:=await part.read_chunk():
                size+=len(chunk)
                if size>100*1024*1024:raise ValueError('文件超过100MB，请按卷拆分上传。')
                f.write(chunk)
        name='manga_series/'+target.name
        text=source_text('',name)
        if not text:raise ValueError('文件内没有可读取的正文。')
        return web.json_response({'name':name,'characters':len(text),'filename':part.filename,'preview':text[:3000]})
    except (ValueError,zipfile.BadZipFile,ElementTree.ParseError,KeyError) as e:return web.json_response({'error':str(e)},status=400)

@routes.get('/dapao/manga/projects')
async def projects(request):
    rows=[]
    for p in root().glob('*/project.json'):
        try:
            d=json.loads(p.read_text('utf-8'));project_path(d['id'])
            rows.append({k:d.get(k) for k in ('id','title','status','updated_at')}|{'pages':len(d.get('pages',[]))})
        except (ValueError,KeyError,OSError):continue
    return web.json_response({'projects':sorted(rows,key=lambda d:d.get('updated_at') or 0,reverse=True)})

@routes.get('/dapao/manga/novel/{key}')
async def novel_download(request):
    try:
        data=load(request.match_info['key'])
        text=data.get('adapted_novel_text') or data.get('novel',{}).get('text') or data.get('source','')
        if not text:raise ValueError('还没有可下载的正文。')
        return web.Response(body=text.encode('utf-8-sig'),content_type='text/plain',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(data['title']+'.txt')})
    except (ValueError,AttributeError) as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/review-decision')
async def review_decision(request):
    try:
        body=await request.json();key=body['project'];index=int(body['index'])
        if body.get('state') not in ('confirmed','needs_changes','unreviewed'):raise ValueError('未知校稿状态')
        with LOCK:
            data=load(key)
            if not data or not 0<=index<len(data.get('pages',[])):raise ValueError('校稿页码不存在')
            page=data['pages'][index];stamp=review_stamp(data,page)
            if body.get('stamp')!=stamp:raise ValueError('页面已更新，请重新查看当前图后再确认')
            if not page.get('output') or page.get('rendered_rev')!=page.get('rev',0):raise ValueError('请先生成当前版本图片')
            audit=quality_state(data,page).get('audit',{})
            record={'state':body['state'],'stamp':stamp,'audit_id':audit.get('id'),'at':time.time(),'note':str(body.get('note',''))[:2000],'actor':'manual'}
            if body['state']=='unreviewed':page.pop('review_decision',None)
            else:page['review_decision']=record
            page.setdefault('review_decision_history',[]).append(record);write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path)})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/export')
async def export_route(request):
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请等当前步骤完成或暂停后导出。')
        result=await asyncio.to_thread(export_project,key,body.get('formats',['pdf','zip']),bool(body.get('partial',False)),bool(body.get('require_confirmed',False)))
        return web.json_response({'export':result})
    except (ValueError,KeyError,OSError) as e:return web.json_response({'error':str(e)},status=400)

@routes.get('/dapao/manga/download/{key}/{name}')
async def download_export(request):
    try:
        key=request.match_info['key'];project_path(key);name=request.match_info['name']
        if not re.fullmatch(r'(?:book|partial|proof|proof-partial)-\d+\.(?:pdf|zip)',name):raise ValueError('无效的导出文件。')
        path=Path(folder_paths.get_output_directory())/'manga_series'/key/'exports'/name
        if not path.is_file():raise ValueError('导出文件不存在。')
        return web.FileResponse(path,headers={'Content-Disposition':f'attachment; filename="{name}"'})
    except ValueError as e:return web.json_response({'error':str(e)},status=400)

@routes.post('/dapao/manga/restore')
async def restore_image(request):
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请在当前任务完成或暂停后恢复历史。')
        with LOCK:
            data=load(key);item=data['pages'][int(body['index'])]
            if item['rev']!=int(body['rev']):raise ValueError('此页已经更新，请重新打开。')
            h=item['history'][int(body['history_index'])];saved=h['ticket'].get('page_snapshot')
            if not saved:raise ValueError('这份早期历史未保存完整分镜，可下载原图；新生成版本支持整体恢复。')
            snapshot(key,data,'restore');item.update(copy.deepcopy(saved));item['rev']+=1;item['output']=h['files'][0];item['rendered_rev']=item['rev'];item['status']='done'
            item.pop('dirty_panels',None);item.pop('whole_page_dirty',None)
            t=copy.deepcopy(h['ticket']);t.update(rev=item['rev'],restored_from=int(body['history_index']))
            item['history'].append({'at':time.time(),'files':h['files'],'ticket':t});write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path)})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)

NODE_CLASS_MAPPINGS={'DapaoMangaPage':DapaoMangaPage,'DapaoMangaSave':DapaoMangaSave,'DapaoMangaRegionLatent':DapaoMangaRegionLatent}
NODE_DISPLAY_NAME_MAPPINGS={k:v.define_schema().display_name for k,v in NODE_CLASS_MAPPINGS.items()}


@routes.post('/dapao/manga/calibrate')
async def calibrate_regions(request):
    """Map clickable editing areas to the current image; never change prompts/revision."""
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请在当前任务完成后校准成图区域。')
        with LOCK:
            data=load(key)
            if data is None:raise ValueError('作品不存在。')
            page=data['pages'][int(body['index'])]
            if page.get('rev',0)!=int(body['rev']):raise ValueError('页面已更新，请重新打开编辑器。')
            if not page.get('output'):raise ValueError('请先生成漫画页。')
            image_hash=hashlib.sha256(image_path(page['output']).read_bytes()).hexdigest()
            if body.get('image_sha256')!=image_hash:raise ValueError('成图已更新，不能将旧图选区应用到新图。')
            boxes=body['boxes']
            if not isinstance(boxes,dict) or set(boxes)!={p['id'] for p in page['panels']}:raise ValueError('校准区域必须与当前页面的分区一一对应。')
            for b in boxes.values():
                if not isinstance(b,list) or len(b)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in b) or not 0<=b[0]<b[2]<=1 or not 0<=b[1]<b[3]<=1:raise ValueError('区域边界必须在画面内且有正面积。')
            page['region_map']={'image_sha256':image_hash,'boxes':boxes,'at':time.time()}
            write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path)})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)


@routes.post('/dapao/manga/lettering')
async def correct_region_text(request):
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请在当前任务完成后修正文字。')
        from .manga_lettering import replace_text
        with LOCK:
            data=load(key);index=int(body['index']);page=data['pages'][index]
            if page['rev']!=int(body['rev']):raise ValueError('页面已更新，请重新打开编辑器。')
            if not page.get('output') or page.get('rendered_rev')!=page['rev']:raise ValueError('请先完成当前修改的出图，再单独修正文字。')
            pi=int(body['panel'])-1
            if not 0<=pi<len(page['panels']):raise ValueError('请选择有效的区域。')
            if body.get('text_kind','dialogue') not in ('dialogue','scene'):raise ValueError('未知文字用途。')
            base=copy.deepcopy(page['output']);path=image_path(base);sha=hashlib.sha256(path.read_bytes()).hexdigest()
            if body.get('image_sha256')!=sha:raise ValueError('底图已更新，请重新框选文字。')
            desc={'filename':f'{page["id"]}_letter_{uuid.uuid4().hex[:12]}.png','subfolder':f'manga_series/{key}/pages','type':'output'}
            output_root=Path(folder_paths.get_output_directory()).resolve();destination=(output_root/desc['subfolder']/desc['filename']).resolve()
            if not destination.is_relative_to(output_root) or destination.exists():raise ValueError('文字修正输出路径无效。')
            result=replace_text(path,destination,body['box'],body['text'],body.get('foreground','#000000'),body.get('background','#ffffff'))
            remember_render_state(page);snapshot(key,data,'lettering')
            previous=next((h['ticket'] for h in reversed(page.get('history',[])) if base in h.get('files',[])),{})
            text_kind=body.get('text_kind','dialogue')
            if text_kind=='dialogue':
                page['panels'][pi]['dialogue']=body['text'].strip()
            else:
                # Scene lettering belongs to the drawing direction, never spoken dialogue.
                target=page['panels'][pi]
                location=','.join(str(round(float(v),4)) for v in body['box'])
                marker=f'场景文字校正[{location}]：'
                target['prompt']='\n'.join(line for line in target.get('prompt','').splitlines() if not line.startswith(marker))
                target['prompt']+='\n'+marker+json.dumps(body['text'].strip(),ensure_ascii=False)+'。这是该位置路牌、纸面等场景内文字，不是人物对白或旁白；不新增气泡。'
            page['rev']+=1
            ticket=copy.deepcopy(previous);ticket.update(project=key,collection='pages',index=index,item_id=page['id'],rev=page['rev'],seed=page['seed'],prompt=single_page_direction(data,page))
            ticket['region']={'panel':pi+1,'box':body['box'],'base':base,'base_sha256':sha,'method':'deterministic-lettering','text_kind':text_kind,'request':body['text'].strip(),'pixel_box':result['pixel_box'],'outside_pixels_preserved':True,'lettering':result}
            ticket['page_snapshot']={k:copy.deepcopy(page[k]) for k in ('title','summary','prompt','panels','seed') if k in page}
            page.setdefault('history',[]).append({'at':time.time(),'files':[desc],'ticket':ticket})
            page.update(output=desc,rendered_rev=page['rev'],status='done');page.pop('dirty_panels',None);page.pop('whole_page_dirty',None)
            # Geometry did not change: keep a calibrated map bound to the new image.
            if page.get('region_map',{}).get('image_sha256')==sha:page['region_map']['image_sha256']=hashlib.sha256(image_path(desc).read_bytes()).hexdigest()
            write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path),'lettering':result})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)


@routes.post('/dapao/manga/flip-region')
async def flip_region(request):
    """Exact reversible horizontal flip inside a selected rectangle, no inference."""
    try:
        body=await request.json();key=body['project']
        if key in ACTIVE:raise ValueError('请在当前任务完成后翻转选区。')
        with LOCK:
            data=load(key);index=int(body['index']);page=data['pages'][index]
            if page['rev']!=int(body['rev']):raise ValueError('页面已更新，请重新打开编辑器。')
            if not page.get('output') or page.get('rendered_rev')!=page['rev']:raise ValueError('请先完成当前内容修改的出图，再翻转选区。')
            pi=int(body['panel'])-1
            if not 0<=pi<len(page['panels']):raise ValueError('请选择有效的区域。')
            box=body['box']
            if not isinstance(box,list) or len(box)!=4 or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in box) or not 0<=box[0]<box[2]<=1 or not 0<=box[1]<box[3]<=1:raise ValueError('请框选画面内有效的矩形。')
            base=copy.deepcopy(page['output']);path=image_path(base);sha=hashlib.sha256(path.read_bytes()).hexdigest()
            if body.get('image_sha256')!=sha:raise ValueError('底图已更新，请重新框选。')
            with Image.open(path) as original:result=original.copy()
            w,h=result.size;pixels=[round(v*n) for v,n in zip(box,(w,h,w,h))]
            if pixels[2]-pixels[0]<2 or pixels[3]-pixels[1]<2:raise ValueError('选区太小，请重新框选。')
            result.paste(result.crop(pixels).transpose(Image.Transpose.FLIP_LEFT_RIGHT),(pixels[0],pixels[1]))
            desc={'filename':f'{page["id"]}_flip_{uuid.uuid4().hex[:12]}.png','subfolder':f'manga_series/{key}/pages','type':'output'}
            output_root=Path(folder_paths.get_output_directory()).resolve();destination=(output_root/desc['subfolder']/desc['filename']).resolve()
            if not destination.is_relative_to(output_root) or destination.exists():raise ValueError('选区输出路径无效。')
            result.save(destination,format='PNG')
            remember_render_state(page);snapshot(key,data,'flip-region')
            previous=next((h['ticket'] for h in reversed(page.get('history',[])) if base in h.get('files',[])),{})
            page['rev']+=1
            ticket=copy.deepcopy(previous);ticket.update(project=key,collection='pages',index=index,item_id=page['id'],rev=page['rev'],seed=page['seed'])
            ticket['region']={'panel':pi+1,'box':box,'base':base,'base_sha256':sha,'method':'horizontal-flip','pixel_box':pixels,'outside_pixels_preserved':True,'request':'仅水平翻转当前图片的矩形选区；提示词保持不变。'}
            ticket['page_snapshot']={k:copy.deepcopy(page[k]) for k in ('title','summary','prompt','panels','seed') if k in page}
            page.setdefault('history',[]).append({'at':time.time(),'files':[desc],'ticket':ticket})
            page.update(output=desc,rendered_rev=page['rev'],status='done');page.pop('dirty_panels',None);page.pop('whole_page_dirty',None)
            if page.get('region_map',{}).get('image_sha256')==sha:page['region_map']['image_sha256']=hashlib.sha256(destination.read_bytes()).hexdigest()
            write(key,data)
        return web.json_response({'project':annotate_quality(data,image_path),'transform':{'method':'horizontal-flip','pixel_box':pixels}})
    except (ValueError,KeyError,IndexError,TypeError) as e:return web.json_response({'error':str(e)},status=400)
