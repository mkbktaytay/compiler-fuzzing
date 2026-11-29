#!/usr/bin/env python3
"""Prepare genuine GCC basic-block feedback for the original FeatureFuzz strategy."""
import argparse
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save,digest,now
TAG='releases/gcc-13.2.0'

def verify(cfg):
 root=Path(cfg['generators']['featurefuzz']['native_dir']);p=root/'manifest.json'
 if not p.exists():raise RuntimeError('FeatureFuzz requires native instrumented GCC; prepare_feature_native.py must succeed; random-strategy fallback disabled')
 m=load(p)
 if m.get('coverage_abi')!='__AFL_BB_SHM_ID' or not m.get('total_sites'):raise RuntimeError('Invalid native FeatureFuzz feedback manifest')
 for name,sha in m['files'].items():
  p=root/name
  if not p.exists() or digest(p.read_bytes())!=sha:raise RuntimeError('FeatureFuzz native artifact changed: '+name)
 return m

def prepare(cfg,jobs):
 root=Path(cfg['generators']['featurefuzz']['native_dir']).resolve();root.mkdir(parents=True,exist_ok=True)
 with (root/'build.lock').open('a') as lock:
  print('Preparing native FeatureFuzz GCC coverage (first build may take hours)...',flush=True);fcntl.flock(lock,fcntl.LOCK_EX)
  if (root/'manifest.json').exists():verify(cfg);print('Native FeatureFuzz feedback ready',flush=True);return
  source=root/'source'
  if not (source/'.git').exists():subprocess.run(['git','clone','--depth','1','--branch',TAG,'https://github.com/gcc-mirror/gcc.git',str(source)],check=True)
  commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
  if commit!=subprocess.check_output(['git','-C',str(source),'rev-parse',TAG+'^{commit}'],text=True).strip():raise RuntimeError('GCC tag mismatch')
  subprocess.run(['docker','build','-t','compiler-fuzzing:feature-native-v1','-f',str(ROOT/'docker/feature.Dockerfile'),str(ROOT)],check=True)
  image=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','compiler-fuzzing:feature-native-v1'],text=True).strip()
  base=['docker','run','--rm','--network','none','--memory','4g','--pids-limit','256','--user','0:0',
   '--mount','type=bind,src='+str(root)+',dst=/native','--mount','type=bind,src='+str(ROOT)+',dst=/framework,readonly',image]
  subprocess.run(base+['clang-18','-O2','-fPIC','-c','/framework/native/feature_coverage.c','-o','/native/coverage-runtime.o'],check=True)
  (root/'build').mkdir(exist_ok=True)
  flags=['--prefix=/native/install','--disable-bootstrap','--disable-multilib','--enable-languages=c,c++',
   '--disable-libsanitizer','--disable-libquadmath','--disable-libgomp','--disable-libatomic','--without-isl']
  env=['env','CC=clang-18','CXX=clang++-18','CFLAGS=-O2 -fno-pie -fsanitize-coverage=trace-pc',
   'CXXFLAGS=-O2 -fno-pie -fsanitize-coverage=trace-pc','LDFLAGS=-no-pie /native/coverage-runtime.o']
  subprocess.run(base+['sh','-c','cd /native/build && exec "$@"','build',*env,'/native/source/configure',*flags],check=True)
  subprocess.run(base+['make','-C','/native/build','-j'+str(jobs),'all-gcc'],check=True)
  subprocess.run(base+['make','-C','/native/build','install-gcc'],check=True)
  # The compiler under test uses the common distro's libstdc++13 for linking generated C++20 inputs.
  setup='''from pathlib import Path
import os,glob,subprocess
root=Path('/native/install');inc=root/'include/c++/13.2.0';inc.parent.mkdir(parents=True,exist_ok=True)
if not inc.exists():inc.symlink_to('/usr/include/c++/13')
for name in ('g++','gcc'):
 p=root/'bin'/name
 if p.is_symlink():
  data=p.read_bytes();p.unlink();p.write_bytes(data);p.chmod(0o755)
'''
  subprocess.run(base+['python3','-c',setup],check=True)
  binaries=[p for p in (root/'install').rglob('*') if p.is_file() and p.name in ('gcc','g++','cc1','cc1plus','collect2','lto1') and not p.is_symlink()]
  subprocess.run(base+['python3','/framework/scripts/feature_covmap.py',*[str(Path('/native')/p.relative_to(root)) for p in binaries],'--out','/native/coverage-map.json'],check=True)
  mapping=load(root/'coverage-map.json')
  files={str(p.relative_to(root)):digest(p.read_bytes()) for p in (root/'install').rglob('*') if p.is_file()}
  save(root/'manifest.json',{'gcc_tag':TAG,'commit':commit,'flags':flags,'image_id':image,'coverage_abi':'__AFL_BB_SHM_ID',
    'coverage_unit':'native compiled basic-block locations with collision-free global IDs','total_sites':mapping['total_sites'],
    'map':mapping,'files':files,'runtime_sha256':digest((ROOT/'native/feature_coverage.c').read_bytes()),'created':now()})
  verify(cfg);print('FeatureFuzz native GCC coverage ready:',mapping['total_sites'],'sites',flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config');p.add_argument('--jobs',type=int,default=2);p.add_argument('--check',action='store_true');a=p.parse_args()
 try:
  cfg=config(a.config)
  if a.check:print(json.dumps(verify(cfg)))
  else:prepare(cfg,a.jobs)
 except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:p.exit(1,str(exc)+'\n')
