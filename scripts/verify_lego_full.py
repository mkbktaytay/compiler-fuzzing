#!/usr/bin/env python3
"""Zero paid API: native conversion -> extraction -> I/O -> profiling -> new DB -> synthesis -> common oracle."""
import copy
import json
import os
from pathlib import Path
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler,HTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save
from pipeline.sandbox import Sandbox
from pipeline.differential import evaluate
from generators.api_client import APIClient
from generators.lego_offline import prepare,ready_database
from generators.methods import generate

calls=[]
class Fixture(BaseHTTPRequestHandler):
 def do_POST(self):
  req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  assert req['model']=='DeepSeek-V4.1-Flash' and req['thinking']=={'type':'disabled'}
  assert req['max_tokens']==512 and req['temperature']==.7 and req['top_p']==.7
  assert req['stop']==['</s>','[INST]']
  assert req['messages'][0]['role']=='system' and 'Convert the given C program' in req['messages'][1]['content']
  calls.append(req)
  i=len(calls)
  text='```c\nunsigned int fixture_block_'+str(i)+'(unsigned int a, unsigned int b) { unsigned int x = a * 3u + b; unsigned int y = (x ^ (x >> 3u)) + 5u; return y * 7u + a; }\n```'
  body={'id':'lego-fixture-'+str(i),'object':'chat.completion','created':0,'model':req['model'],
   'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':text}}],
   'usage':{'prompt_tokens':100,'completion_tokens':30,'total_tokens':130,'prompt_tokens_details':{'cached_tokens':20}}}
  self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(body).encode())
 def log_message(self,*args):pass

if __name__=='__main__':
 server=HTTPServer(('127.0.0.1',0),Fixture);threading.Thread(target=server.serve_forever,daemon=True).start()
 os.environ['LLM_API_KEY']='fixture-only';os.environ['LLM_BASE_URL']=f'http://127.0.0.1:{server.server_port}/v1';os.environ.pop('OPENAI_MODEL',None)
 cfg=config();cfg['measurement']['enabled']=False;cfg['generators']['legofuzz']['offline_attempts']=2
 cfg['generators']['legofuzz']['io_pairs']=2;cfg['generators']['legofuzz']['stage_timeout']=1800
 run=ROOT/'logs'/('lego-full-fixture-'+time.strftime('%Y%m%dT%H%M%S'));run.mkdir(parents=True,exist_ok=False)
 save(run/'fixture-only.json',{'fixture_only':True,'paid_requests':0})
 client=APIClient(cfg['llm'],run/'api-requests.jsonl')
 try:
  offline=prepare(cfg,client,run,run/'legofuzz/rep-0',1)
  assert len(calls)==2 and offline['api_requests']==2
  assert abs(offline['api_cost_cny']-.0008016)<1e-12,offline
  assert offline['usable_profiled_functions']>0
  before=client.requests
  reused=prepare(cfg,client,run,run/'legofuzz/rep-0',1)
  assert client.requests==before and reused==offline,'Resume must not repeat paid requests'
  cfg['_lego_database']=offline
  source=run/'online'
  g=generate('legofuzz','legofuzz-r0-00000',1,source,cfg,client)
  assert g['status']=='GENERATED',g
  assert g['database_sha256']==offline['database_sha256']
  with Sandbox(cfg,g['source_dir']) as box:result=evaluate(cfg,g,box)
  save(run/'evaluation.json',result)
  assert result['valid'],result
  manifest={'fixture_only':True,'groups':['legofuzz'],'repetitions':1,'pilot':True,'mode':'attempts','config':cfg,
    'compiler_versions':{'gcc':'fixture environment GCC','clang':'fixture environment Clang 18.1.3'},
    'api_model':client.model,'pricing_cny_per_million':cfg['llm']['pricing_cny_per_million']}
  save(run/'manifest.json',manifest)
  save(run/'legofuzz/rep-0/legofuzz-r0-00000/record.json',{'case_id':'legofuzz-r0-00000','generator':'legofuzz','repetition':0,'seed':1,'generation':g,'evaluation':result,'evaluation_seconds':1})
  sys.path.insert(0,str(ROOT/'scripts'))
  from analyze_results import analyze
  frames=analyze(run)
  assert abs(frames['summary'][0]['api_cost_cny']-offline['api_cost_cny'])<1e-12
  efficiency=load(run/'analysis/efficiency.json')[0]
  assert efficiency['offline_cost_status']=='MEASURED' and efficiency['online_api_cost_cny']==0
  assert efficiency['input_tokens']==200 and efficiency['output_tokens']==60
  report={'fixture_only':True,'paid_requests':0,'passed':True,'run':str(run),'offline':offline,
    'new_database_used':True,'common_oracle_valid':True,'remaining_limitation':'real DeepSeek response quality not verified by fixture'}
  save(ROOT/'logs/lego-full-verification.json',report)
  print('LEGO FULL WORKFLOW VERIFIED:',run,flush=True)
 finally:server.shutdown()
