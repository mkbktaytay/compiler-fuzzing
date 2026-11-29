#!/usr/bin/env python3
"""Fetch pinned source subsets without executing upstream setup scripts."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,save,load,digest
TARGET=ROOT/'third_party/methods'

def setup(check=False):
 specs=load(ROOT/'config/method-sources.json')
 snapshot=load(TARGET/'manifest.json') if (TARGET/'manifest.json').exists() else {}
 for name,spec in specs.items():
  destination=TARGET/name
  valid=name in snapshot and all((destination/f).exists() and digest((destination/f).read_bytes())==sha for f,sha in snapshot[name]['files'].items())
  if not valid:
   if check: raise RuntimeError('Missing or changed snapshot: '+name)
   with tempfile.TemporaryDirectory(prefix='compiler-method-') as temp:
    source=Path(temp)/'source'
    subprocess.run(['git','init','-q',str(source)],check=True)
    subprocess.run(['git','-C',str(source),'remote','add','origin',spec['repository']],check=True)
    subprocess.run(['git','-C',str(source),'fetch','--depth=1','origin',spec['commit']],check=True)
    subprocess.run(['git','-C',str(source),'checkout','FETCH_HEAD','--',*spec['selection']],check=True)
    for rel in spec['selection']:
     file=source/rel; dest=destination/rel
     dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest)
   snapshot[name]={k:spec[k] for k in ('repository','commit')}
   snapshot[name]['files']={f:digest((destination/f).read_bytes()) for f in spec['selection']}
  print(name,spec['commit'],'OK',flush=True)
 TARGET.mkdir(parents=True,exist_ok=True)
 save(TARGET/'manifest.json',snapshot)
 llvm=TARGET/'WhiteFox/llvm-source'
 expected=load(ROOT/'config/whitefox-source.json')
 for entry in expected:
  dest=llvm/entry['file']
  if not dest.exists() or digest(dest.read_bytes())!=entry['sha256']:
   if check:raise RuntimeError('Missing or changed LLVM source: '+str(dest))
   data=urllib.request.urlopen(entry['url'],timeout=120).read()
   if digest(data)!=entry['sha256']:raise RuntimeError('LLVM download checksum mismatch')
   dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
 save(llvm/'manifest.json',expected)
 import tqdm
 dest=TARGET/'python/tqdm'
 if not dest.exists():
  if check:raise RuntimeError('Missing tqdm for native LegoFuzz worker')
  shutil.copytree(Path(tqdm.__file__).parent,dest,ignore=shutil.ignore_patterns('__pycache__'))
 save(TARGET/'python/provenance.json',{'package':'tqdm','version':importlib.metadata.version('tqdm')})
 print('All pinned methods and WhiteFox source ready.',flush=True)

if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true')
 try:setup(p.parse_args().check)
 except (RuntimeError,OSError,subprocess.CalledProcessError) as exc:p.exit(1,str(exc)+'\n')
