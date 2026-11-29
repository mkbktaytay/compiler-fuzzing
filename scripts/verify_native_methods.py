#!/usr/bin/env python3
"""Zero paid calls: real native feedback, two rounds, isolated compilation and evaluation."""
import argparse
import copy
import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT, config, load, save
from pipeline.sandbox import Sandbox
from pipeline.validator import syntax_check
from pipeline.differential import evaluate
from generators.api_client import APIClient
from generators import methods, csmith_generator, yarpgen_generator
from pipeline.fuzz4all_environment import check as check_c23
from generators.fuzz4all_chat import SYSTEM as FUZZ4ALL_SYSTEM

CODE = '''#include <stdio.h>
static unsigned varargs_func(unsigned x, ...) {return x * 3u + 1u;}
int main(void) {unsigned x=3u; for(unsigned i=0;i<8;i++) x=varargs_func(x,i);
printf("%u\\n",x); return 0;}
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--generators',nargs='+',choices=methods.GROUPS,default=list(methods.GROUPS))
    args=parser.parse_args()
    cfg=config();cfg['measurement']['enabled']=False
    # Smaller batches exercise the identical algorithms; these are fixtures, not experiments.
    cfg['generators']['fuzz4all']['batch_size']=2
    cfg['generators']['whitefox']['batch_size']=1
    cfg['generators']['featurefuzz']['batch_size']=2
    cfg['generators']['legofuzz']['mode']='bundled'
    run=ROOT/'logs'/('native-fixture-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%f'))
    save(run/'manifest.json',{'fixture_only':True,'paid_requests':0,'config':cfg,'groups':args.generators})
    methods.preflight(args.generators)
    calls=[]

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            calls.append(request)
            prompt=json.dumps(request['messages'])
            if 'You are an auto-prompting tool' in prompt:
                content='Generate a short complex C program using unsigned arithmetic, loops and functions.'
            elif 'Please describe the C++ code that can trigger' in prompt:
                content='Use a static variadic function without va_start, called from main with unused extra arguments.'
            elif 'complete the missing feature descriptions' in prompt:
                content='The unsigned arithmetic is combined with a loop and a static variadic function.'
            elif request['messages'][0].get('content')==FUZZ4ALL_SYSTEM:
                content='Here is the program:\n```c\n'+CODE.replace('#include <stdio.h>', '#include <stdio.h>\n#include <stdckdint.h>\n#include <stdbit.h>').replace('unsigned x=3u;', 'int checked=0; if(ckd_add(&checked,40,2)) return 1; unsigned x=stdc_count_ones(7u);')+'```\nExplanation follows.'
            else:content=CODE
            response={'id':'fixture-'+str(len(calls)),'object':'chat.completion','created':0,'model':request['model'],
                'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':content}}],
                'usage':{'prompt_tokens':100,'completion_tokens':30,'total_tokens':130}}
            self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    server=HTTPServer(('127.0.0.1',0),Fixture)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    saved={key:os.environ.get(key) for key in ('LLM_API_KEY','LLM_BASE_URL','LLM_MODEL')}
    os.environ.update(LLM_API_KEY='fixture-only',LLM_BASE_URL=f'http://127.0.0.1:{server.server_port}/v1',LLM_MODEL='DeepSeek-V4.1-Flash')
    summary={'fixture_only':True,'paid_requests':0,'run':str(run),'methods':{}}
    try:
        with Sandbox(cfg) as box:
            summary['c23_preflight']=check_c23(cfg,box)
        client=APIClient(cfg['llm'],run/'requests.jsonl')
        for name in args.generators:
            count=40 if name=='whitefox' else 4 if name in ('fuzz4all','featurefuzz') else 2
            records=[];representative=None
            for index in range(count):
                case=f'{name}-r0-{index:05d}';directory=run/name/'rep-0'/case
                directory.mkdir(parents=True)
                current=copy.deepcopy(cfg);current['_remaining_attempts']=count-index
                if name in ('csmith','yarpgen'):
                    generator=csmith_generator if name=='csmith' else yarpgen_generator
                    record=generator.generate(case,index+1,directory,current)
                else:record=methods.generate(name,case,index+1,directory,current,client)
                assert record['status']=='GENERATED',(name,index,record['status'])
                records.append(record)
                if representative is None:representative=record
            with Sandbox(cfg,representative['source_dir']) as box:
                syntax=syntax_check(cfg,representative,box)
                matrix=evaluate(cfg,representative,box)
            if name in ('fuzz4all','whitefox','featurefuzz'):
                assert all(r['status']=='SUCCESS' for r in syntax.values()),(name,syntax)
                assert matrix['valid'],(name,matrix)
            result={'generated':count,'api_requests':sum(r.get('api_requests',0) for r in records),
                    'syntax':syntax,'evaluation':matrix}
            work=run/name/'rep-0'/f'{name}-r0-native-{name}'
            if name=='whitefox':
                state=load(work/'state.json')
                assert state['round']==2 and len(state['pool'])==20 and not state['pending_outputs']
                assert any(state['pool'].values()),'Real LLVM target probes never fired'
                assert len(list((work/'requirements').glob('*.txt')))==20
                assert any(r['chosen_examples'] for r in (load(p) for p in (work/'round-2').glob('*-prompt.json')))
                result.update(native_rounds=2,targets=20,rewarded_targets=sum(bool(v) for v in state['pool'].values()))
            elif name=='featurefuzz':
                state=load(work/'state.json')
                assert state['coverage'] and state['new_features'] and not state['pending_outputs']
                result.update(coverage_sites=records[-2]['coverage_sites'],seed_features=len(state['new_features']))
            elif name=='fuzz4all':
                state=load(run/name/'rep-0'/'fuzz4all-r0-fuzz4all-state.json')
                assert state['prev_example'] and state['native_autoprompt'] and not state['pending_outputs']
                requests=[r for r in calls if r['messages'][0].get('content')==FUZZ4ALL_SYSTEM]
                assert requests and all(r.get('stop') and r['max_tokens']==4096 for r in requests)
                assert all('```' not in Path(r['source_dir'],'test.c').read_text() for r in records)
                result.update(native_autoprompt=True,native_batches=2)
            summary['methods'][name]=result
            save(run/'summary.json',summary)
            print('VERIFIED',name,flush=True)
        summary['api_fixture_calls']=len(calls)
        save(run/'summary.json',summary)
        save(ROOT/'logs/native-methods-verification.json',summary)
        print('VERIFIED:',run,flush=True)
    finally:
        server.shutdown()
        for key,value in saved.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value


if __name__=='__main__':main()
