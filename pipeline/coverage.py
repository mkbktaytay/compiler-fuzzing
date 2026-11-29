"""LLVM source coverage from llvm-cov/llvm-profdata, never from Pass traces."""
import collections
import itertools
import json
import re
from pathlib import Path
from .common import digest

TARGETS = {
 'LoopVectorize': r'/Transforms/Vectorize/LoopVectoriz[^/]*\.(cpp|h)$',
 'InstCombine': r'/Transforms/InstCombine/',
 'GVN': r'/Transforms/Scalar/(New)?GVN\.cpp$',
 'LICM': r'/Transforms/Scalar/LICM\.cpp$',
 'SLPVectorizer': r'/Transforms/Vectorize/SLPVectorizer\.cpp$',
}

def filename_key(name):
    name=name.replace('\\','/')
    at=name.find('/llvm/lib/')
    return name[at+1:] if at>=0 else name

def parse_lcov(lines, scope='/llvm/lib/'):
    """Branch IDs are stable within an identical instrumented compiler binary."""
    files={};current=None
    for line in lines:
        line=line.rstrip('\n')
        if line.startswith('SF:'):
            raw=line[3:]
            current={'lines':set(),'branches':set(),'functions':set(),'line_universe':set(),'branch_universe':set(),
                'function_universe':set(),'totals':{}}
            if scope not in raw:current=None;continue
            files[filename_key(raw)]=current
        elif current is not None:
            key,_,value=line.partition(':')
            if key=='DA':
                number,count,*rest=value.split(',');current['line_universe'].add(number)
                if int(count)>0:current['lines'].add(number)
            elif key=='BRDA':
                number,block,branch,count=value.split(',');branch_id=','.join((number,block,branch))
                current['branch_universe'].add(branch_id)
                if count!='-' and int(count)>0:current['branches'].add(branch_id)
            elif key=='FNDA':
                count,name=value.split(',',1);current['function_universe'].add(name)
                if int(count)>0:current['functions'].add(name)
            elif key in ('LF','LH','BRF','BRH','FNF','FNH'):current['totals'][key]=int(value)
    rows={name:{k:sorted(v) if isinstance(v,set) else v for k,v in record.items()} for name,record in files.items()}
    return {'files':rows,'scope':scope,'identity':'llvm-cov LCOV line / branch outcome / function IDs; identical binary required'}

def coverage_sets(report):
    return {kind:{name+':'+item for name,row in report.get('files',{}).items() for item in row.get(kind,[])}
            for kind in ('lines','branches','functions')}

def summarize_lcov(report, pattern=None):
    files=[(name,r) for name,r in report.get('files',{}).items() if not pattern or re.search(pattern,'/'+name)]
    result={}
    for kind,found,total in [('line','LH','LF'),('branch','BRH','BRF'),('function','FNH','FNF')]:
        covered=sum(r['totals'].get(found,len(r[{'line':'lines','branch':'branches','function':'functions'}[kind]])) for _,r in files)
        count=sum(r['totals'].get(total,len(r[{'line':'line_universe','branch':'branch_universe','function':'function_universe'}[kind]])) for _,r in files)
        result[kind+'_covered']=covered;result[kind+'_total']=count
        result[kind+'_coverage']=covered/count if count else None
    result['files']=len(files)
    return result

def summarize_regions(document, scope='/llvm/lib/', pattern=None):
    covered=count=0
    for section in document.get('data',[]):
        for f in section.get('files',[]):
            name=f.get('filename','')
            if scope not in name or (pattern and not re.search(pattern,name)):continue
            r=f.get('summary',{}).get('regions',{});covered+=r.get('covered',0);count+=r.get('count',0)
    return {'region_covered':covered,'region_total':count,'region_coverage':covered/count if count else None}

def complementarity(reports):
    """Only compare coverage measured with the same binary/cohort/optimizations."""
    if not reports:return {'status':'NOT_MEASURED','methods':{},'pairs':[]}
    identities={r['measurement_identity'] for r in reports.values()}
    if len(identities)!=1:raise ValueError('Coverage compiler/scope/cohort differs across methods')
    sets={name:coverage_sets(r) for name,r in reports.items()}
    answer={'status':'MEASURED' if len(sets)>1 else 'SINGLE_METHOD_ONLY','compared_methods':sorted(sets),'methods':{},'pairs':[]}
    for name,items in sets.items():
        answer['methods'][name]={}
        for kind,own in items.items():
            others=set().union(*(s[kind] for method,s in sets.items() if method!=name))
            answer['methods'][name][kind]={'covered':len(own),
                'unique_contribution':len(own-others) if len(sets)>1 else None,
                'unique_ids':sorted(own-others) if len(sets)>1 else []}
    for a,b in itertools.combinations(sorted(sets),2):
        row={'left':a,'right':b}
        for kind in ('lines','branches','functions'):
            x,y=sets[a][kind],sets[b][kind];union=x|y
            row[kind]={'union':len(union),'intersection':len(x&y),'left_only':len(x-y),'right_only':len(y-x),
                'gain_over_best':len(union)-max(len(x),len(y)),'jaccard':len(x&y)/len(union) if union else None}
        answer['pairs'].append(row)
    return answer
