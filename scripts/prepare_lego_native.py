#!/usr/bin/env python3
"""Prepare pinned native extractor/profiler and hashed real-world C corpus; no LLM calls."""
import argparse
import base64
import concurrent.futures
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import shutil
import sys
import urllib.request
import os
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,digest,inventory,load,save,now

IMAGE='compiler-fuzzing:lego-native-v1'

def native_identity(cfg):
    root=Path(cfg['generators']['legofuzz']['native_dir'])
    path=root/'manifest.json'
    if not path.exists():raise RuntimeError('LegoFuzz native prerequisites missing; run scripts/prepare_lego_native.py')
    m=load(path)
    pin=load(ROOT/'config/method-sources.json')['LegoFuzz']['commit']
    if m.get('commit')!=pin:raise RuntimeError('LegoFuzz native commit differs')
    for rel,sha in m['files'].items():
        p=root/rel
        if not p.exists() or digest(p.read_bytes())!=sha:raise RuntimeError('LegoFuzz native binary changed: '+str(p))
    return m

def _corpus(cfg):
    settings=cfg['generators']['legofuzz'];root=Path(settings['corpus_dir']).resolve()
    expected=load(ROOT/settings['corpus_manifest']);root.mkdir(parents=True,exist_ok=True)
    def download(entry):
        dest=root/entry['path'];data=dest.read_bytes() if dest.exists() else None
        def valid(b):return b is not None and hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==entry['git_blob']
        if not valid(data):
            url='https://raw.githubusercontent.com/brenocfg/AnghaBench/'+expected['commit']+'/'+entry['path']
            for attempt in range(3):
                try:
                    request=urllib.request.Request('https://api.github.com/repos/brenocfg/AnghaBench/git/blobs/'+entry['git_blob'],headers={'Accept':'application/vnd.github+json'})
                    try:
                        response=json.load(urllib.request.urlopen(request,timeout=15));data=base64.b64decode(response['content'])
                    except (OSError,KeyError,ValueError):
                        mirror='https://cdn.jsdelivr.net/gh/brenocfg/AnghaBench@'+expected['commit']+'/'+entry['path']
                        try:data=urllib.request.urlopen(mirror,timeout=15).read()
                        except OSError:data=urllib.request.urlopen(url,timeout=20).read()
                    if not valid(data):raise RuntimeError('Corpus Git blob mismatch: '+entry['path'])
                    break
                except (OSError,RuntimeError):
                    if attempt==2:raise
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as stream:
                stream.write(data);temporary=stream.name
            os.replace(temporary,dest)
        print('LegoFuzz corpus verified:',entry['path'],flush=True)
        return {'file':entry['path'],'sha256':digest(data),'git_blob':entry['git_blob'],'bytes':len(data)}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:files=list(pool.map(download,expected['files']))
    save(root/'manifest.json',{**expected,'verified_files':files,'created':now()})
    print('LegoFuzz real-code corpus ready:',root,len(files),'files',flush=True)

def corpus(cfg):
    root=Path(cfg['generators']['legofuzz']['corpus_dir']);root.mkdir(parents=True,exist_ok=True)
    with (root/'download.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _corpus(cfg)

def prepare(cfg,jobs,tools_only=False):
    root=Path(cfg['generators']['legofuzz']['native_dir']).resolve();root.mkdir(parents=True,exist_ok=True)
    with (root/'build.lock').open('a') as lock:
        print('Preparing LegoFuzz native extraction/profiling tools (waiting for any existing build)...',flush=True)
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (root/'manifest.json').exists():
            native_identity(cfg);print('LegoFuzz native tools already verified',flush=True)
        else:
            subprocess.run(['docker','build','-t',IMAGE,'-f',str(ROOT/'docker/lego.Dockerfile'),str(ROOT)],check=True)
            image=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',IMAGE],text=True).strip()
            base=['docker','run','--rm','--network','none','--user','0:0','--memory','3g','--pids-limit','256',
                '--mount','type=bind,src='+str(ROOT/'third_party')+',dst=/tools,readonly',
                '--mount','type=bind,src='+str(root)+',dst=/native',image]
            compat=root/'source'
            shutil.copytree(ROOT/'third_party/methods/LegoFuzz/dbconstructor',compat,dirs_exist_ok=True)
            header=compat/'functionextractor/src/HeaderExtractor.cpp'
            code=header.read_text()
            original=digest(code)
            code=code.replace('                            bool ModuleImported,\n','')
            header.write_text(code)
            patch={'file':'functionextractor/src/HeaderExtractor.cpp','before_sha256':original,'after_sha256':digest(code),'reason':'Clang 18 PPCallbacks has 10 parameters; remove unused Clang 20 ModuleImported parameter; transformation logic unchanged'}
            for component in ('functionextractor','profiler'):
                build='/native/build18/'+component
                subprocess.run(base+['cmake','-S','/native/source/'+component,'-B',build,
                    '-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_C_COMPILER=/usr/bin/clang-18',
                    '-DCMAKE_CXX_COMPILER=/usr/bin/clang++-18','-DLLVM_DIR=/usr/lib/llvm-18/lib/cmake/llvm',
                    '-DClang_DIR=/usr/lib/llvm-18/lib/cmake/clang','-DCMAKE_CXX_FLAGS=-march=x86-64'],check=True)
                subprocess.run(base+['cmake','--build',build,'--parallel',str(jobs)],check=True)
            paths=['build18/functionextractor/bin/functionextractor','build18/profiler/bin/profiler']
            save(root/'manifest.json',{'commit':load(ROOT/'config/method-sources.json')['LegoFuzz']['commit'],
                'image_id':image,'files':{p:digest((root/p).read_bytes()) for p in paths},
                'llvm':'18.1.3; upstream permits LLVM >=18','compatibility_patches':[patch],'python_dependencies':{'diopter':'0.0.31'},
                'optional_checks':{'CompCert':'not installed; upstream checks if available','TypeSanitizer':'not installed; upstream checks if available'},
                'created':now()})
            native_identity(cfg)
    if not tools_only:corpus(cfg)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config');p.add_argument('--jobs',type=int,default=2);p.add_argument('--check',action='store_true');p.add_argument('--corpus-only',action='store_true');p.add_argument('--tools-only',action='store_true');args=p.parse_args()
    try:
        cfg=config(args.config)
        if args.check:print(json.dumps(native_identity(cfg)))
        elif args.corpus_only:corpus(cfg)
        else:prepare(cfg,args.jobs,args.tools_only)
    except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:p.exit(1,str(exc)+'\n')
