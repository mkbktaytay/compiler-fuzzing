#!/usr/bin/env python3
"""Verify genuine coverage transport on a trusted fixture, then all six automatic workflows."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler,HTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save
from pipeline.sandbox import Sandbox
from pipeline.measurement import install_helpers,operation
from pipeline.coverage import complementarity

def coverage_fixture():
    cfg=config();cfg['sandbox']['image']='compiler-fuzzing:coverage-builder';cfg['measurement']['coverage']['enabled']=False
    destination=ROOT/'logs'/('coverage-fixture-'+time.strftime('%Y%m%dT%H%M%S'))
    destination.mkdir(parents=True,exist_ok=False)
    source='/work/fixture-source/llvm/lib/Transforms/Vectorize/LoopVectorize.cpp'
    code='int main(int argc,char **argv){if(argc>1){volatile int x=argc;return x==0;}return 0;}\n'
    reports={}
    with Sandbox(cfg) as box:
        install_helpers(box)
        box.run(['python3','-c','from pathlib import Path;import sys;p=Path(sys.argv[1]);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(sys.argv[2])',source,code],5)
        built=box.run(['/usr/bin/clang-18','-x','c','-O0','-fprofile-instr-generate','-fcoverage-mapping',source,'-o','/work/coverage-fixture'],15)
        assert built['exit_code']==0,built
        for name,args in [('left',['one']),('right',[])]:
            spec={'mode':'coverage-compile','key':name,'argv':['/work/coverage-fixture',*args],
                'profdata':'/usr/bin/llvm-profdata-18','timeout':15}
            row=operation(box,spec,destination,'fixture',name)
            assert row['status']=='SUCCESS',row
            row=operation(box,{'mode':'coverage-export','key':name,'cov':'/usr/bin/llvm-cov-18',
                'binary':'/work/coverage-fixture','scope':'/llvm/lib/','identity':'same-trusted-fixture-binary','timeout':30},destination,'fixture',name)
            assert row['status']=='MEASURED',row
            box.copy_out(row['directory'],destination/name)
            reports[name]=load(destination/name/'coverage.json')
    combined=complementarity(reports)
    assert combined['pairs'][0]['branches']['gain_over_best']>0,combined
    assert reports['left']['summary']['branch_covered']>0
    assert reports['left']['targets']['LoopVectorize']['region_covered']>0
    save(destination/'verification.json',{'fixture_only':True,'subject':'trusted small instrumented fixture, NOT an instrumented Clang build',
        'passed':True,'coverage_complementarity':combined})
    print('REAL COVERAGE TRANSPORT FIXTURE:',destination,flush=True)
    return destination

def workflows():
    calls=[]
    class Fixture(BaseHTTPRequestHandler):
        def do_POST(self):
            req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert req['model']=='DeepSeek-V4.1-Flash' and req['thinking']=={'type':'disabled'}
            calls.append(req)
            prompt=json.dumps(req['messages'])
            content='Use bounded unsigned arithmetic, a static function with an unused argument, and a checksum.' if 'Please describe the C++ code that can trigger' in prompt else '#include <stdio.h>\nint main(void){unsigned x=3;for(unsigned i=0;i<8;i++)x=x*3+i;printf("%u\\n",x);return 0;}\n'
            data={'id':'fixture-'+str(len(calls)),'object':'chat.completion','created':0,'model':req['model'],
                'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':content}}],
                'usage':{'prompt_tokens':100,'completion_tokens':30,'total_tokens':130,'prompt_tokens_details':{'cached_tokens':20}}}
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(data).encode())
        def log_message(self,*args):pass
    server=HTTPServer(('127.0.0.1',0),Fixture);threading.Thread(target=server.serve_forever,daemon=True).start()
    env=dict(os.environ,LLM_API_KEY='fixture-only',LLM_BASE_URL=f'http://127.0.0.1:{server.server_port}/v1');env.pop('OPENAI_MODEL',None)
    try:
        cfg=config();cfg['generators']['legofuzz']['mode']='bundled';cfg.pop('_config_path');cfg['experiment']['name']='five-dimension-fixture'
        cfg['measurement']['coverage']['enabled']=False
        with tempfile.TemporaryDirectory(prefix='compiler-metrics-fixture-') as directory:
            import yaml
            path=Path(directory)/'experiment.yaml';path.write_text(yaml.safe_dump(cfg))
            p=subprocess.Popen([sys.executable,'scripts/run_experiment.py','--config',str(path),'--pilot','--attempts','1',
                '--generators','csmith','yarpgen','fuzz4all','whitefox','featurefuzz','legofuzz','--auto-evaluate'],cwd=ROOT,env=env,
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
            run=None
            for line in p.stdout:
                print(line,end='',flush=True)
                if line.startswith('RUN: '):
                    run=Path(line[5:].strip())
                    initial=load(run/'manifest.json');initial['fixture_only']=True;save(run/'manifest.json',initial)
            if p.wait()!=0:raise RuntimeError('Automatic workflow failed')
        assert run is not None
        m=load(run/'manifest.json');m['fixture_only']=True;save(run/'manifest.json',m)
        assert (run/'generation-completed.json').exists() and (run/'metrics/completed.json').exists() and (run/'completed.json').exists()
        assert len(calls)==4,len(calls)
        for name in ('quality','diversity','exploration','bug_finding','efficiency'):
            data=load(run/'analysis'/(name+'.json'));assert len(data)==6,(name,len(data))
        diversity=load(run/'analysis/diversity.json')
        assert all(row['ast_measured_valid_programs']==row['valid_programs'] for row in diversity),diversity
        exploration=load(run/'analysis/exploration.json')
        assert all(row['unique_invoked_passes']>0 for row in exploration),exploration
        assert all(row['llvm_branch_coverage'] is None for row in exploration)
        assert all(row['semantic_valid_rate'] is None for row in load(run/'analysis/quality.json'))
        save(ROOT/'logs/evaluation-verification.json',{'fixture_only':True,'passed':True,'run':str(run),'paid_requests':0,
            'coverage_subject':'separate trusted coverage fixture; instrumented full Clang not built in this verification',
            'auto_workflow_methods':6,'dimensions':5,'api_fixture_calls':len(calls)})
        print('ALL SIX AUTOMATIC WORKFLOWS VERIFIED:',run,flush=True)
    finally:server.shutdown()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--coverage-only',action='store_true');a=p.parse_args()
    coverage_fixture()
    if not a.coverage_only:workflows()
