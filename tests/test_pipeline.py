import copy
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from pipeline.common import config
from pipeline.compiler import compile_status
from pipeline.differential import compare_results,evaluate,fingerprint
from pipeline.reproducer import reproduce
from pipeline.deduplicator import normalize
from generators.code import extract_c_code
from generators.api_client import APIClient,RequestLimit


def process(stdout='',stderr='',exit_code=0,timeout=False):
 return dict(stdout=stdout,stderr=stderr,exit_code=exit_code,timeout=timeout,
             output_limited=False,seconds=.01,cpu_seconds=.01)


def test_multifile_compile_and_ub_screen_gate():
 class Fixture:
  source_path='/src'
  def __init__(self):self.commands=[]
  def run(self,argv,timeout,cwd='/work'):
   self.commands.append(argv)
   if len(argv)==1 and 'ubsan' in argv[0]:
    return process(stderr='runtime error: signed integer overflow',exit_code=1)
   if argv==['/work/clang_O2']:return process(stdout='different')
   if len(argv)==1:return process(stdout='checksum')
   return process()
 fixture=Fixture();cfg=config()
 result=evaluate(cfg,{'source_files':['driver.c','func.c']},fixture)
 builds=[a for a in fixture.commands if '-pedantic-errors' in a]
 assert len(builds)==10 and all('/src/driver.c' in a and '/src/func.c' in a for a in builds)
 assert not result['valid'] and not result['sanitizer_clean']
 mismatches=[f for f in result['failures'] if f['type']=='MISMATCH']
 assert mismatches and all(not f['eligible'] and f['status']=='UB_SUSPECTED' for f in mismatches)


def test_timeout_is_not_an_output_mismatch():
 item={'runtime_status':'SUCCESS','run':process(stdout='1')}
 matrix={k:copy.deepcopy(item) for k in ('gcc_O0','gcc_O2','gcc_O3','clang_O0','clang_O2','clang_O3')}
 matrix['gcc_O2']={'runtime_status':'TIMEOUT','run':process(stdout='partial',timeout=True)}
 assert not compare_results(matrix,True)


def test_three_confirmations_require_same_pair_and_output(tmp_path,monkeypatch):
 import pipeline.reproducer as rep
 cfg=config();f={'type':'MISMATCH','stage':'differential','configurations':['gcc_O0','gcc_O2'],
  'observation':['a','b'],'eligible':True,'status':'CANDIDATE'}
 f['signature']=fingerprint(f)
 other=dict(f,configurations=['gcc_O0','gcc_O3']);other['signature']=fingerprint(other)
 calls=[]
 def changed(*args):
  calls.append(1);return {'failures':[other]}
 monkeypatch.setattr(rep,'evaluate',changed)
 result=reproduce(cfg,{}, {'failures':[f]},tmp_path,object())
 assert len(calls)==3 and not result['failures'][0]['reproducible']


def test_compiler_ice_and_ordinary_rejection_distinct():
 assert compile_status(process(stderr='syntax error',exit_code=1))=='COMPILE_ERROR'
 assert compile_status(process(stderr='internal compiler error',exit_code=1))=='COMPILER_CRASH'
 assert compile_status(process(timeout=True,exit_code=-9))=='COMPILE_TIMEOUT'


def test_api_pricing_cache_and_missing_usage():
 client=object.__new__(APIClient);client.settings=config()['llm']
 assert client.price({'prompt_tokens':100,'completion_tokens':30,'prompt_tokens_details':{'cached_tokens':20}})==pytest.approx(.0004008)
 assert client.price(None) is None
 assert client.price({'input_tokens':100,'output_tokens':30,'input_tokens_details':{'cached_tokens':20}})==pytest.approx(.0004008)


def test_extract_raw_and_fenced_output():
 assert extract_c_code('```c\nint main(void){return 0;}\n```').startswith('int main')
 assert extract_c_code('int main(void){return 0;}').endswith('\n')


def test_transport_retry_records_both_attempts_without_feedback(tmp_path):
 import httpx
 from openai import APIConnectionError
 from types import SimpleNamespace
 class API:
  def __init__(self):self.requests=[]
  def create(self,**kwargs):
   self.requests.append(kwargs)
   if len(self.requests)==1:raise APIConnectionError(request=httpx.Request('POST','http://fixture'))
   return SimpleNamespace(id='response-1',model='DeepSeek-V4.1-Flash',usage=SimpleNamespace(model_dump=lambda:{'prompt_tokens':100,'completion_tokens':30}),
    choices=[SimpleNamespace(message=SimpleNamespace(content='invalid C'))])
 transport=API();client=object.__new__(APIClient)
 client.settings=config()['llm'];client.model='DeepSeek-V4.1-Flash';client.base_url='http://fixture'
 client.ledger=tmp_path/'usage.jsonl';client.requests=0;client.max_requests=2;client.total_known=0
 client.client=SimpleNamespace(chat=SimpleNamespace(completions=transport))
 text,records=client.generate('fixed prompt','case')
 assert text=='invalid C' and len(records)==2
 assert transport.requests[0]==transport.requests[1]
 assert len(transport.requests[0]['messages'])==1
 assert transport.requests[0]['extra_body']=={'thinking':{'type':'disabled'}}
 assert records[0]['cost_cny'] is None
 with pytest.raises(RequestLimit):client.generate('fixed prompt','next-case')
 assert len(transport.requests)==2


def test_normalization_groups_paths_and_addresses():
 assert normalize('/tmp/a.c:32:5 ICE 0xabc')==normalize('/src/b.c:13:9 ICE 0x123')


def test_resume_never_resends_interrupted_generation(tmp_path,monkeypatch):
 import argparse
 import importlib.util
 script=Path(__file__).resolve().parents[1]/'scripts/run_experiment.py'
 spec=importlib.util.spec_from_file_location('resume_runner',script)
 runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
 cfg=config();cfg['experiment']['pilot_attempts']=2
 cfg['llm']['prompt']='prompts/c_generation.txt'
 (tmp_path/'prompts').mkdir();(tmp_path/'prompts/c_generation.txt').write_text('fixed prompt')
 monkeypatch.setattr(runner,'ROOT',tmp_path)
 monkeypatch.setattr(runner,'config',lambda _:copy.deepcopy(cfg))
 monkeypatch.setattr(runner,'source_identity',lambda:{'fixture':'constant'})
 monkeypatch.setattr(runner,'environment',lambda _:dict(image_id='fixture',compiler_versions={},generator_versions={}))
 calls=[]
 def interrupted(case_id,seed,out,cfg):
  calls.append(case_id)
  (out/'source').mkdir()
  raise KeyboardInterrupt()
 monkeypatch.setattr(runner.csmith_generator,'generate',interrupted)
 args=argparse.Namespace(config=None,generators=['csmith'],pilot=True,attempts=2,mode='attempts',seconds=1800,max_requests=None,resume=None,generation_only=True)
 with pytest.raises(KeyboardInterrupt):runner.run(args)
 run=next((tmp_path/'results/runs').iterdir())
 # The first pending attempt is marked interrupted on resume; only next case calls generator.
 def finish(case_id,seed,out,cfg):
  calls.append(case_id)
  (out/'source').mkdir()
  return dict(generator='csmith',seed=seed,status='GENERATION_ERROR',source_files=[],generation_seconds=.01)
 monkeypatch.setattr(runner.csmith_generator,'generate',finish)
 args.resume=str(run)
 runner.run(args)
 assert calls==['csmith-r0-00000','csmith-r0-00001']
 r=json.loads((run/'csmith/rep-0/csmith-r0-00000/record.json').read_text())
 assert r['generation']['status']=='INTERRUPTED'


def test_api_client_reads_llm_export_variables(tmp_path,monkeypatch):
 import generators.api_client as api
 captured={}
 def client(**kwargs):
  captured.update(kwargs)
  return object()
 monkeypatch.setattr(api,'OpenAI',client)
 monkeypatch.setenv('LLM_API_KEY','fixture-secret')
 monkeypatch.setenv('LLM_BASE_URL','https://fixture.example/v1')
 monkeypatch.setenv('OPENAI_API_KEY','unused-old-secret')
 monkeypatch.setenv('OPENAI_BASE_URL','https://unused.example/v1')
 instance=api.APIClient(config()['llm'],tmp_path/'requests.jsonl')
 assert captured['api_key']=='fixture-secret'
 assert captured['base_url']=='https://fixture.example/v1'
 assert instance.base_url=='https://fixture.example/v1'
 assert not (tmp_path/'requests.jsonl').exists()


def test_oom_detected_even_when_worker_dies():
 from pipeline.sandbox import Sandbox,ContainerOOM,InfrastructureError
 box=object.__new__(Sandbox);box.cfg=config();box.name='fixture'
 def call(argv,**kwargs):
  if argv[1]=='exec':raise InfrastructureError('worker exited 137')
  return '{"OOMKilled":true}'
 box._call=call
 with pytest.raises(ContainerOOM):box.run(['gcc'],10)


def test_oom_skips_case_and_continues(tmp_path,monkeypatch):
 import argparse,importlib.util
 from pipeline.sandbox import ContainerOOM
 script=Path(__file__).resolve().parents[1]/'scripts/run_experiment.py'
 spec=importlib.util.spec_from_file_location('oom_runner',script)
 runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
 cfg=config();cfg['llm']['prompt']='prompts/c_generation.txt'
 (tmp_path/'prompts').mkdir();(tmp_path/'prompts/c_generation.txt').write_text('prompt')
 monkeypatch.setattr(runner,'ROOT',tmp_path)
 monkeypatch.setattr(runner,'config',lambda _:copy.deepcopy(cfg))
 monkeypatch.setattr(runner,'source_identity',lambda:{})
 monkeypatch.setattr(runner,'environment',lambda _:dict(image_id='fixture',compiler_versions={}))
 def gen(case_id,seed,out,cfg):
  if seed==1:raise ContainerOOM('generation OOM')
  src=out/'source';src.mkdir();(src/'test.c').write_text('int main(void){return 0;}')
  from pipeline.common import inventory
  return dict(generator='csmith',seed=seed,status='GENERATED',source_files=['test.c'],source_dir=str(src),file_hashes=inventory(src),generation_seconds=.01)
 monkeypatch.setattr(runner.csmith_generator,'generate',gen)
 class Box:
  def __init__(self,*args):pass
  def __enter__(self):return self
  def __exit__(self,*args):pass
 monkeypatch.setattr(runner,'Sandbox',Box)
 seen=[]
 def evaluate(cfg,g,box):
  seen.append(g['seed'])
  if g['seed']==2:raise ContainerOOM('evaluation OOM')
  return dict(valid=True,syntax_valid=True,sanitizer_clean=True,failures=[])
 monkeypatch.setattr(runner,'evaluate',evaluate)
 monkeypatch.setattr(runner,'reproduce',lambda cfg,g,r,*args:r)
 args=argparse.Namespace(config=None,generators=['csmith'],pilot=True,attempts=3,mode='attempts',seconds=1800,max_requests=None,resume=None,generation_only=False)
 run=runner.run(args)
 rs=[json.loads(p.read_text()) for p in sorted(run.glob('csmith/rep-0/*/record.json'))]
 assert [r['status'] for r in rs]==['RESOURCE_LIMIT','RESOURCE_LIMIT','VALID']
 assert seen==[2,3] and (run/'completed.json').exists()
 assert not rs[1]['evaluation']['failures']


def test_new_default_budget_and_deepseek_top_level_cache():
 cfg=config()
 assert cfg['experiment']['attempts_per_run'] * cfg['experiment']['repetitions']==1000
 assert cfg['llm']['default_model']=='DeepSeek-V4.1-Flash'
 client=object.__new__(APIClient);client.settings=cfg['llm']
 assert client.price({'prompt_tokens':100,'completion_tokens':30,'prompt_cache_hit_tokens':20})==pytest.approx(.0004008)
 assert cfg['llm']['max_requests'] >= 1000 * 4 * (cfg['llm']['transport_retries']+1)


def test_staged_evaluation_no_api_and_same_conditions(tmp_path,monkeypatch):
 import importlib.util
 import sys
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
 import evaluate_generated as evaluator
 from pipeline.common import save
 cfg=config();cfg['sandbox']['image']='fixture'
 run=tmp_path/'run'; directory=run/'llm/rep-0'
 save(directory/'case/record.json',{'generation':{'status':'GENERATED'}})
 save(directory/'generation-state.json',{'complete':True})
 save(run/'generation-completed.json',{})
 save(run/'manifest.json',dict(config=cfg,image_id='fixture',source_identity={},groups=['llm'],repetitions=1,attempts=1,mode='attempts'))
 monkeypatch.setattr(evaluator,'source_identity',lambda:{})
 monkeypatch.setattr(evaluator,'environment',lambda c:{'image_id':'fixture'})
 called=[]
 monkeypatch.setattr(evaluator,'evaluate_records',lambda *a:called.append(a))
 monkeypatch.delenv('LLM_API_KEY',raising=False)
 evaluator.evaluate_runs([run],export=False)
 assert len(called)==1 and (run/'completed.json').exists()
 other=tmp_path/'other'; m=json.loads((run/'manifest.json').read_text());m['config']['experiment']['compiler_timeout']=99
 save(other/'manifest.json',m);save(other/'generation-completed.json',{})
 with pytest.raises(ValueError,match='different evaluation'):
  evaluator.evaluate_runs([run,other],export=False)
