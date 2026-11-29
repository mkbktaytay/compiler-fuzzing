#!/usr/bin/env python3
"""Strict native WhiteFox: all upstream LLVM target lines, debug probes, clang/opt."""
import argparse
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save,digest,now
from generators.native_upstream import load_module

TAG='llvmorg-16.0.6'

def verify(cfg):
 root=Path(cfg['generators']['whitefox']['native_dir']);path=root/'manifest.json'
 if not path.exists():raise RuntimeError('Native WhiteFox clang/opt missing; prepare_whitefox_native.py must succeed; no one-target fallback')
 m=load(path)
 expected=load(ROOT/'third_party/methods/WhiteFox/llvm-exec/example.json')
 if len(m['targets'])!=sum(len(v['hints']) for v in expected.values()):raise RuntimeError('WhiteFox target set incomplete')
 for f,sha in m['files'].items():
  p=root/f
  if not p.exists() or digest(p.read_bytes())!=sha:raise RuntimeError('WhiteFox native binary changed: '+f)
 return m

def prepare(cfg,jobs):
 root=Path(cfg['generators']['whitefox']['native_dir']).resolve();root.mkdir(parents=True,exist_ok=True)
 with (root/'build.lock').open('a') as lock:
  print('Preparing native WhiteFox target probes; waiting for any existing build...',flush=True)
  fcntl.flock(lock,fcntl.LOCK_EX)
  if (root/'manifest.json').exists():verify(cfg);print('Native WhiteFox verified',flush=True);return
  source=root/'source'
  if not (source/'.git').exists():
   subprocess.run(['git','clone','--depth','1','--branch',TAG,'--filter=blob:none','--sparse','https://github.com/llvm/llvm-project.git',str(source)],check=True)
   subprocess.run(['git','-C',str(source),'sparse-checkout','set','llvm','clang','cmake'],check=True)
  commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
  tag_commit=subprocess.check_output(['git','-C',str(source),'rev-parse',TAG+'^{commit}'],text=True).strip()
  if commit!=tag_commit:raise RuntimeError('WhiteFox source checkout differs from pinned tag')
  specs=load(ROOT/'third_party/methods/WhiteFox/llvm-exec/example.json');targets=[];missing=[]
  for name,info in specs.items():
   for index,hint in enumerate(info['hints']):
    found=[]
    for rel in hint['codes']:
     path=source/rel
     if path.exists() and hint['target_line'] in path.read_text():found.append(rel)
    if not found:missing.append({'pass':name,'target_line':hint['target_line'],'files':hint['codes']});continue
    targets.append({'pass':name,'index':index,'key':name+'_oneshot_'+str(index),'source_files':hint['codes'],
     'probe_file':found[0],'target_line':hint['target_line'],'functions':hint['func']})
  save(root/'targets.json',targets)
  if missing:
   save(root/'missing-targets.json',missing)
   raise RuntimeError('Pinned LLVM does not contain all original WhiteFox targets: '+json.dumps(missing))
  sys.path.insert(0,str(ROOT/'third_party/methods/WhiteFox/llvm-exec'))
  native=load_module('whitefox_original_instrumentation',ROOT/'third_party/methods/WhiteFox/llvm-exec/add_instrument.py')
  for entry in targets:
   path=source/entry['probe_file'];before=path.read_text()
   native.add_line_after_code(str(path),entry['target_line'])
   after=path.read_text()
   if before==after and entry['target_line']+'\\n' not in after:raise RuntimeError('WhiteFox probe not inserted')
  subprocess.run(['docker','build','-t','compiler-fuzzing:coverage-builder','-f',str(ROOT/'docker/coverage.Dockerfile'),str(ROOT)],check=True)
  image=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','compiler-fuzzing:coverage-builder'],text=True).strip()
  base=['docker','run','--rm','--network','none','--user','0:0','--memory','5g','--pids-limit','256','--mount','type=bind,src='+str(root)+',dst=/native',image]
  flags=['-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DLLVM_ENABLE_ASSERTIONS=ON','-DLLVM_ENABLE_PROJECTS=clang','-DLLVM_TARGETS_TO_BUILD=X86',
   '-DCMAKE_C_COMPILER=clang-18','-DCMAKE_CXX_COMPILER=clang++-18','-DLLVM_USE_LINKER=lld-18','-DLLVM_INCLUDE_TESTS=OFF',
   '-DLLVM_INCLUDE_BENCHMARKS=OFF','-DLLVM_INCLUDE_EXAMPLES=OFF','-DLLVM_ENABLE_ZLIB=OFF','-DLLVM_ENABLE_ZSTD=OFF','-DLLVM_PARALLEL_LINK_JOBS=1']
  subprocess.run(base+['cmake','-S','/native/source/llvm','-B','/native/build',*flags],check=True)
  subprocess.run(base+['cmake','--build','/native/build','--target','clang','opt','--parallel',str(jobs)],check=True)
  install=root/'install';(install/'bin').mkdir(parents=True,exist_ok=True)
  for name in ('clang','opt'):shutil.copy2(root/'build/bin'/name,install/'bin'/name)
  shutil.copytree(root/'build/lib/clang',install/'lib/clang',dirs_exist_ok=True)
  files={str(p.relative_to(root)):digest(p.read_bytes()) for p in install.rglob('*') if p.is_file()}
  save(root/'manifest.json',{'llvm_tag':TAG,'commit':commit,'targets':targets,'image_id':image,'files':files,'flags':flags,
   'instrumentation':'original WhiteFox add_line_after_code; scan all hint source files to resolve multi-file target',
   'oracle_is_separate':True,'created':now()})
  verify(cfg);print('WhiteFox all native target probes prepared:',len(targets),flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config');p.add_argument('--jobs',type=int,default=2);p.add_argument('--check',action='store_true');a=p.parse_args()
 try:
  cfg=config(a.config)
  if a.check:print(json.dumps(verify(cfg)))
  else:prepare(cfg,a.jobs)
 except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:p.exit(1,str(exc)+'\n')
