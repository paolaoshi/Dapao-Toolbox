"""Ordered lossless ZIP and image PDF export. Uses cloud's existing reportlab."""
import hashlib
import json
import time
import zipfile
from pathlib import Path
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from .manga_quality import quality_state


def export_book(data, image_path, output_dir, formats=('pdf','zip'), partial=False, require_confirmed=False):
    if not data.get('pages'):raise ValueError('还没有漫画页面，请先完成拆页和出图。')
    formats=list(dict.fromkeys(formats))
    if not formats or any(f not in ('pdf','zip') for f in formats):raise ValueError('请选择PDF或ZIP格式。')
    pages=[];missing=[]
    for p in data['pages']:
        if not p.get('output') or p.get('rendered_rev')!=p.get('rev',0):missing.append(p['index']);continue
        path=image_path(p['output'])
        with Image.open(path) as im:im.verify()
        pages.append((p,path))
    if missing and not partial:raise ValueError('整本尚未完成，缺少或待重绘页：'+', '.join(map(str,missing[:30]))+'。可继续生成，或明确选择“仅导出已完成页”。')
    if not pages:raise ValueError('没有已完成的当前版本图片可以导出。')
    unconfirmed=[p['index'] for p,_ in pages if quality_state(data,p)['state']!='confirmed']
    if require_confirmed and unconfirmed:raise ValueError('确认稿要求逐页确认；尚未确认页：'+', '.join(map(str,unconfirmed[:30]))+'。可以先导出检查稿。')
    edition='confirmed' if not unconfirmed else 'proof'
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    stem=(('partial' if missing else 'book') if edition=='confirmed' else ('proof-partial' if missing else 'proof'))+'-'+str(time.time_ns())
    manifest={'project':data['id'],'title':data['title'],'complete':not missing,'page_count':len(pages),'planned_pages':len(data['pages']),'missing_pages':missing,'edition':edition,'unconfirmed_pages':unconfirmed,'review_counts':{'confirmed':len(pages)-len(unconfirmed),'pending':len(unconfirmed)},'pages':[]}
    for p,path in pages:manifest['pages'].append({'index':p['index'],'id':p['id'],'title':p['title'],'seed':p['seed'],'rev':p.get('rev',0),'image':f'{p["index"]:05d}_{p["id"]}.png','sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
    files=[]
    if 'pdf' in formats:
        path=output_dir/(stem+'.pdf');temp=output_dir/(stem+'.pdf.tmp')
        pdf=canvas.Canvas(str(temp),pageCompression=1);pdf.setTitle(data['title']+(' · 检查稿' if edition=='proof' else ' · 确认稿'));pdf.setAuthor('MOSS连续漫画')
        for _,image_file in pages:
            with Image.open(image_file) as im:
                w,h=im.size;size=(w*72/150,h*72/150);pdf.setPageSize(size)
                pdf.drawImage(ImageReader(im),0,0,width=size[0],height=size[1],preserveAspectRatio=True);pdf.showPage()
        pdf.save();temp.replace(path);files.append(path)
    if 'zip' in formats:
        path=output_dir/(stem+'.zip');temp=output_dir/(stem+'.zip.tmp')
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_STORED) as archive:
            for (_,image_file),entry in zip(pages,manifest['pages']):archive.write(image_file,entry['image'])
            archive.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        with zipfile.ZipFile(temp) as archive:
            if archive.testzip():raise ValueError('ZIP校验失败，请重新导出。')
        temp.replace(path);files.append(path)
    (output_dir/(stem+'.json')).write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf-8')
    return {'at':time.time(),**manifest,'files':[{'filename':p.name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]}
