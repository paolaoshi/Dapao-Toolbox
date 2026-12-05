"""Version-bound review state. No model inference and no image mutation."""
import hashlib,json,time,uuid
from functools import lru_cache

def review_stamp(data,page):
    cast_ids={c for p in page.get('panels',[]) for c in p.get('characters',[])}
    payload={'rev':page.get('rev',0),'rendered_rev':page.get('rendered_rev'),'output':page.get('output'),
        'cast':[{k:c.get(k) for k in ('id','rev','appearance','reference')} for c in data.get('characters',[]) if c['id'] in cast_ids]}
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def quality_state(data,page):
    stamp=review_stamp(data,page)
    if not page.get('output'):return {'state':'not_generated','label':'待生成','stamp':stamp,'issues':[]}
    if page.get('rendered_rev')!=page.get('rev',0):return {'state':'stale','label':'待重绘','stamp':stamp,'issues':[]}
    audit=page.get('ai_review',{});audit=audit if audit.get('stamp')==stamp else {}
    decision=page.get('review_decision',{})
    current=decision.get('stamp')==stamp and decision.get('audit_id')==audit.get('id')
    issues=audit.get('issues',[])
    if current and decision.get('state')=='confirmed':state,label='confirmed','已确认'
    elif current and decision.get('state')=='needs_changes':state,label='needs_changes','需修改'
    elif any(i['severity']=='major' for i in issues):state,label='needs_changes','AI发现待核查问题'
    elif issues or audit.get('uncertain_checks'):state,label='needs_review','待复核'
    elif audit:state,label='ai_clear','AI初检完成 · 待确认'
    else:state,label='unreviewed','已生成 · 待校稿'
    return {'state':state,'label':label,'stamp':stamp,'issues':issues,'audit':audit,'decision':decision if current else None}

@lru_cache(maxsize=256)
def _image_digest(path,size,mtime):
    from pathlib import Path
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def annotate_quality(data,image_path=None):
    counts={k:0 for k in ('not_generated','stale','unreviewed','needs_review','needs_changes','ai_clear','confirmed')}
    for page in data.get('pages',[]):
        page['quality']=quality_state(data,page);counts[page['quality']['state']]+=1
        if image_path and page.get('output'):
            path=image_path(page['output']);stat=path.stat();page['current_image_sha256']=_image_digest(str(path),stat.st_size,stat.st_mtime_ns)
    data['quality_counts']=counts
    return data

def validate_review(value,panel_count):
    if not isinstance(value,dict) or not isinstance(value.get('issues'),list) or not isinstance(value.get('summary'),str):
        raise ValueError('成图校稿需要summary文字与issues列表')
    issues=[];position_warnings=[]
    if len(value['issues'])>30:raise ValueError('单页校稿问题数异常')
    for issue in value['issues']:
        if not isinstance(issue,dict):raise ValueError('校稿问题格式错误')
        panel=issue.get('panel');severity=issue.get('severity')
        if type(panel) is not int or not 0<=panel<=100:raise ValueError('校稿格号必须为0至100的整数')
        if severity not in ('major','minor'):raise ValueError('校稿严重程度无效')
        row={'panel':panel,'severity':severity}
        for field in ('category','evidence','expected','suggestion'):
            if not isinstance(issue.get(field),str) or not issue[field].strip():raise ValueError('校稿缺少'+field)
            row[field]=issue[field].strip()[:1600]
        if panel>panel_count:
            # Extra drawn panels are a visual defect, not malformed JSON. Keep
            # the observation as a whole-page issue without indexing a missing
            # planned region or silently treating it as a known real panel.
            row.update(panel=0,reported_panel=panel,severity='major')
            row['evidence']=f'AI标注成图第{panel}格，超出规划的{panel_count}格；实际格数与位置需人工复核。'+row['evidence']
            position_warnings.append(f'AI格号{panel}超出规划范围，已保留为整页问题，不能直接定位到已规划区域。')
        issues.append(row)
    uncertain=value.get('uncertain_checks',[])
    if not isinstance(uncertain,list) or any(not isinstance(x,str) for x in uncertain):raise ValueError('不确定项应为文字列表')
    return {'summary':value['summary'].strip()[:3000],'issues':issues,'uncertain_checks':[x[:600] for x in (position_warnings+uncertain)[:20]]}

def needs_ai_review(data,page):
    return bool(page.get('output') and page.get('rendered_rev')==page.get('rev',0) and page.get('ai_review',{}).get('stamp')!=review_stamp(data,page))
