"""Trusted measurement helper; invoked only inside the Docker sandbox."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from pipeline.exploration import ast_features, pass_activity
from pipeline.coverage import parse_lcov, summarize_lcov, summarize_regions, TARGETS

def invoke(argv, timeout, directory, env=None):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    stdout=directory/'stdout';stderr=directory/'stderr'
    with stdout.open('wb') as out,stderr.open('wb') as err:
        try:
            p=subprocess.run(argv,stdout=out,stderr=err,timeout=timeout,env=env)
            code=p.returncode;timed=False
        except subprocess.TimeoutExpired:code=None;timed=True
    return {'argv':argv,'exit_code':code,'timeout':timed,
        'status':'TIMEOUT' if timed else 'SUCCESS' if code==0 else 'COMMAND_ERROR',
        'stdout_bytes':stdout.stat().st_size,'stderr_bytes':stderr.stat().st_size,
        'stderr_sample':stderr.read_bytes()[:4096].decode(errors='replace')}

def measure(spec):
    mode=spec['mode'];work=Path('/work/measure');work.mkdir(exist_ok=True)
    if mode in ('ast','passes'):
        with tempfile.TemporaryDirectory(dir=work) as directory:
            result=invoke(spec['argv'],spec['timeout'],directory)
            log=Path(directory)/('stdout' if mode=='ast' else 'stderr')
            if result['status']=='SUCCESS':
                try:
                    result['features']=ast_features(json.loads(log.read_text())) if mode=='ast' else pass_activity(log.read_text(errors='replace'))
                    if mode=='passes' and result['features']['pass_events']==0:result['status']='NO_PASS_EVENTS'
                except (ValueError,MemoryError,RecursionError) as exc:result.update(status='PARSE_ERROR',error=type(exc).__name__)
            result['artifact_sha256']=hashlib.sha256(log.read_bytes()).hexdigest()
            return result
    if mode=='coverage-compile':
        group=Path('/work/coverage')/spec['key'];raw=group/'raw';raw.mkdir(parents=True,exist_ok=True)
        for f in raw.glob('*.profraw'):f.unlink()
        env=dict(os.environ,LLVM_PROFILE_FILE=str(raw/'%m-%p.profraw'))
        result=invoke(spec['argv'],spec['timeout'],work,env)
        profiles=list(raw.glob('*.profraw'))
        if result['status']=='SUCCESS' and profiles:
            aggregate=group/'aggregate.profdata';target=group/'next.profdata'
            inputs=([str(aggregate)] if aggregate.exists() else [])+[str(f) for f in profiles]
            merged=invoke([spec['profdata'],'merge','-sparse',*inputs,'-o',str(target)],spec['timeout'],work,
                dict(os.environ,LLVM_PROFILE_FILE='/work/tool-%p.profraw'))
            result['merge']=merged
            if merged['status']=='SUCCESS':os.replace(target,aggregate)
            else:result['status']='PROFILE_MERGE_ERROR'
        elif result['status']=='SUCCESS':result['status']='MISSING_PROFILE'
        result['profile_files']=len(profiles)
        for f in profiles:f.unlink()
        return result
    if mode=='coverage-export':
        aggregate=Path('/work/coverage')/spec['key']/'aggregate.profdata'
        if not aggregate.exists():return {'status':'NO_SUCCESSFUL_PROFILES'}
        destination=Path('/work/coverage/export')/spec['key'];destination.mkdir(parents=True,exist_ok=True)
        base=[spec['cov'],'export',spec['binary'],'-instr-profile='+str(aggregate)]
        env=dict(os.environ,LLVM_PROFILE_FILE='/work/tool-%p.profraw')
        # LCOV is streamed, avoiding multi-GB per-function JSON for a compiler.
        result=invoke(base+['-format=lcov'],spec['timeout'],work,env)
        if result['status']!='SUCCESS':return result
        with (work/'stdout').open() as stream:report=parse_lcov(stream,scope=spec['scope'])
        if not report['files']:return {'status':'EMPTY_COVERAGE_SCOPE','scope':spec['scope']}
        with (work/'stdout').open('rb') as src,gzip.open(destination/'coverage.lcov.gz','wb') as dst:shutil.copyfileobj(src,dst)
        summary=invoke(base+['-summary-only'],spec['timeout'],work,env)
        if summary['status']!='SUCCESS':return summary
        document=json.loads((work/'stdout').read_text())
        report.update(summary={**summarize_lcov(report),**summarize_regions(document,spec['scope'])},
            targets={name:{**summarize_lcov(report,pattern),**summarize_regions(document,spec['scope'],pattern)} for name,pattern in TARGETS.items()},
            measurement_identity=spec['identity'],status='MEASURED')
        (destination/'coverage.json').write_text(json.dumps(report))
        (destination/'llvm-cov-summary.json').write_text(json.dumps(document))
        shutil.copyfile(aggregate,destination/'aggregate.profdata')
        return {'status':'MEASURED','summary':report['summary'],'targets':report['targets'],'directory':str(destination)}
    raise ValueError('Unknown measurement mode: '+mode)

if __name__=='__main__':
    print(json.dumps(measure(json.loads(sys.argv[1]))))
