#!/usr/bin/env python3
"""Build once: LLVM/Clang 18.1.3 with genuine source coverage, in a separate toolchain."""
import argparse
import fcntl
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save,digest,now

REPOSITORY='https://github.com/llvm/llvm-project.git'
TAG='llvmorg-18.1.3'

def check(cfg, required=True):
    settings=cfg.get('measurement',{}).get('coverage',{})
    if not settings.get('enabled'):return {'status':'NOT_MEASURED','reason':'disabled explicitly in config'}
    root=Path(settings['toolchain_dir']);manifest=root/'manifest.json'
    if not manifest.exists():
        if required:raise RuntimeError('Instrumented Clang not ready; run python3 scripts/prepare_coverage.py (the method wrapper does this automatically)')
        return {'status':'NOT_PREPARED'}
    m=load(manifest)
    if m.get('llvm_tag')!=TAG or not m.get('source_coverage_enabled'):
        raise RuntimeError('Coverage toolchain has wrong source version or missing instrumentation')
    for name,expected in m['files'].items():
        p=root/name
        if not p.exists() or digest(p.read_bytes())!=expected:raise RuntimeError('Coverage toolchain changed: '+str(p))
    return {'status':'READY','manifest':m,'identity':digest(json.dumps(m,sort_keys=True))}

def prepare(cfg,jobs):
    settings=cfg['measurement']['coverage']
    if not settings['enabled']:print('Source coverage explicitly disabled');return
    install=Path(settings['toolchain_dir']).resolve();cache=install.parent;cache.mkdir(parents=True,exist_ok=True)
    with (cache/'build.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (install/'manifest.json').exists():
            print('Coverage toolchain ready:',check(cfg)['identity'],flush=True);return
        print('Building instrumented Clang 18.1.3 once. This can take hours; no generation/API requests begin until it is ready.',flush=True)
        source=cache/'source'
        if not (source/'.git').exists():
            subprocess.run(['git','clone','--depth','1','--branch',TAG,'--filter=blob:none','--sparse',REPOSITORY,str(source)],check=True)
            subprocess.run(['git','-C',str(source),'sparse-checkout','set','llvm','clang','cmake'],check=True)
        tag_commit=subprocess.check_output(['git','-C',str(source),'rev-parse',TAG+'^{commit}'],text=True).strip()
        commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
        if commit!=tag_commit:raise RuntimeError('Existing source checkout differs from pinned LLVM tag')
        flags=['-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_C_COMPILER=/usr/bin/clang-18',
            '-DCMAKE_CXX_COMPILER=/usr/bin/clang++-18','-DLLVM_USE_LINKER=lld-18',
            '-DLLVM_ENABLE_PROJECTS=clang','-DLLVM_TARGETS_TO_BUILD=X86','-DLLVM_ENABLE_ASSERTIONS=ON',
            '-DLLVM_INCLUDE_TESTS=OFF','-DLLVM_INCLUDE_EXAMPLES=OFF','-DLLVM_INCLUDE_BENCHMARKS=OFF',
            '-DLLVM_ENABLE_TERMINFO=OFF','-DLLVM_ENABLE_LIBXML2=OFF','-DLLVM_ENABLE_ZLIB=OFF','-DLLVM_ENABLE_ZSTD=OFF',
            '-DLLVM_PARALLEL_LINK_JOBS=1','-DCMAKE_C_FLAGS=-fprofile-instr-generate -fcoverage-mapping',
            '-DCMAKE_CXX_FLAGS=-fprofile-instr-generate -fcoverage-mapping','-DCMAKE_EXE_LINKER_FLAGS=-fprofile-instr-generate']
        subprocess.run(['docker','build','-t','compiler-fuzzing:coverage-builder','-f',str(ROOT/'docker/coverage.Dockerfile'),str(ROOT)],check=True)
        build_image=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','compiler-fuzzing:coverage-builder'],text=True).strip()
        # This trusted build container has no API environment and no generated programs.
        base=['docker','run','--rm','--network','none','--user','0:0','--memory','5g','--pids-limit','256',
            '--mount','type=bind,src='+str(cache)+',dst=/build',build_image]
        subprocess.run(base+['cmake','-S','/build/source/llvm','-B','/build/build',*flags],check=True)
        subprocess.run(base+['cmake','--build','/build/build','--target','clang','--parallel',str(jobs)],check=True)
        install.mkdir(parents=True,exist_ok=True)
        code='''from pathlib import Path
import shutil,subprocess,json,os,sys
root=Path(sys.argv[1]);(root/'bin').mkdir(parents=True,exist_ok=True)
shutil.copy2('/build/build/bin/clang',root/'bin/clang')
shutil.copytree('/build/build/lib/clang',root/'lib/clang',dirs_exist_ok=True)
for name in ('llvm-cov','llvm-profdata'):shutil.copy2('/usr/bin/'+name+'-18',root/'bin'/name)
# Run the instrumented compiler, not an instrumented generated executable.
source=Path('/tmp/probe.c');source.write_text('unsigned f(unsigned x){return x*2;}'+chr(10))
for old in Path('/build').glob('probe-*.profraw'):old.unlink()
version=subprocess.check_output([str(root/'bin/clang'),'--version'],text=True)
assert 'version 18.1.3' in version,version
env=dict(os.environ,LLVM_PROFILE_FILE='/build/probe-%m-%p.profraw')
subprocess.run([str(root/'bin/clang'),'-O2','-c',str(source),'-o','/tmp/probe.o'],env=env,check=True)
profiles=list(Path('/build').glob('probe-*.profraw'))
assert profiles,'Instrumented compiler emitted no profile'
subprocess.run([str(root/'bin/llvm-profdata'),'merge','-sparse',*[str(p) for p in profiles],'-o','/build/probe.profdata'],check=True)
with open('/build/probe-summary.json','w') as out:
 subprocess.run([str(root/'bin/llvm-cov'),'export',str(root/'bin/clang'),'-instr-profile=/build/probe.profdata','-summary-only'],stdout=out,check=True)
data=json.loads(Path('/build/probe-summary.json').read_text())
assert any('/llvm/lib/Transforms/' in f['filename'] and f['summary']['lines']['covered']>0 for d in data['data'] for f in d['files']),'No LLVM optimizer source coverage'
'''
        subprocess.run(base+['python3','-c',code,'/build/'+install.name],check=True)
        files={str(p.relative_to(install)):digest(p.read_bytes()) for p in install.rglob('*') if p.is_file()}
        save(install/'manifest.json',{'llvm_tag':TAG,'commit':commit,'repository':REPOSITORY,'flags':flags,
            'source_coverage_enabled':True,'build_image':build_image,'files':files,'created':now(),
            'scope':'LLVM lib source; separate supplementary instrumented build, oracle image unchanged',
            'verified':'instrumented clang compiled probe, profdata merged, llvm-cov optimizer lines covered'})
        print('Coverage toolchain ready:',check(cfg)['identity'],flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config');p.add_argument('--jobs',type=int,default=2);p.add_argument('--check',action='store_true')
    a=p.parse_args()
    if a.jobs<1:p.error('--jobs must be positive')
    try:
        cfg=config(a.config)
        if a.check:print(json.dumps(check(cfg)))
        else:prepare(cfg,a.jobs)
    except (OSError,RuntimeError,subprocess.CalledProcessError) as exc:p.exit(1,str(exc)+'\n')
