#!/usr/bin/env python3
"""Freeze and independently diagnose a saved differential candidate; no API calls."""
import argparse,copy,json,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save,inventory,now
from pipeline.sandbox import Sandbox
p=argparse.ArgumentParser();p.add_argument('--record',required=True,type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
r=load(a.record); run=next(x for x in a.record.resolve().parents if (x/'manifest.json').exists());m=load(run/'manifest.json');cfg=copy.deepcopy(m['config']);out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
src=Path(r['generation']['source_dir']);assert inventory(src)==r['generation']['file_hashes']
if not (out/'source').exists():shutil.copytree(src,out/'source')
save(out/'original-record.json',r);save(out/'original-manifest.json',m)
save(out/'frozen.json',{'record':str(a.record.resolve()),'source_hashes':inventory(src),'image_id':m['image_id'],'stdin':'empty','arguments':[],'timestamp':now()})
results={}
with Sandbox(cfg,out/'source') as box:
 for cc in ('gcc','clang'):
  results[cc+'-version']=box.run([cfg['compilers'][cc]['path'],'--version'],10)
  for opt in ('O0','O1','O2','O3'):
   for sanitizer in ('none','undefined,address'):
    name=cc+'-'+opt+'-'+sanitizer.replace(',','-');exe='/work/'+name
    flags=[] if sanitizer=='none' else ['-fsanitize='+sanitizer,'-fno-sanitize-recover=all']
    argv=[cfg['compilers'][cc]['path'],'-std=c11','-pedantic-errors','-'+opt,*flags,'/src/test.c','-o',exe]
    cr=box.run(argv,30);item={'compile':cr,'runs':[]}
    if cr['exit_code']==0:
     item['runs']=[box.run([exe],10) for _ in range(3)]
    results[name]=item;save(out/'diagnostics.json',results)
    print(name,cr['exit_code'],[(x['exit_code'],x['stdout'].strip(),x['stderr'][:100]) for x in item['runs']],flush=True)
 # Isolate vectorization and backend optimization effects.
 for flags in (['-fno-vectorize'],['-fno-slp-vectorize'],['-fno-vectorize','-fno-slp-vectorize'],['-Xclang','-disable-llvm-passes'],['-mllvm','-opt-bisect-limit=0']):
  key='clang-O2 '+' '.join(flags);exe='/work/check'
  cr=box.run(['/usr/bin/clang','-std=c11','-O2',*flags,'/src/test.c','-o',exe],30)
  results[key]={'compile':cr,'runs':[box.run([exe],10)] if cr['exit_code']==0 else []};save(out/'diagnostics.json',results)
  print(key,[(x['stdout'].strip(),x['exit_code']) for x in results[key]['runs']],flush=True)
 # More permissive diagnostics, without treating defined unsigned wrap as UB.
 results['warnings']=box.run(['/usr/bin/clang','-std=c11','-Wall','-Wextra','-Wconversion','-Wunsequenced','-fsyntax-only','/src/test.c'],30)
 save(out/'diagnostics.json',results)
