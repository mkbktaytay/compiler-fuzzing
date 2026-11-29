"""Native method contracts: original prompts, feedback, languages and exported provider."""
import base64
import json
from pathlib import Path
import sys
import zlib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,config,load,save


def test_native_defaults_remove_csmith_restrictions_and_enable_full_methods():
 cfg=config()
 assert cfg['generators']['csmith']['args']==[]
 assert cfg['generators']['fuzz4all']['batch_size']==30
 assert cfg['generators']['featurefuzz']['strategy']=='coverage_guided_feature'
 assert cfg['generators']['whitefox']['target_manifest']=='llvm-exec/example.json'
 targets=load(ROOT/'third_party/methods/WhiteFox/llvm-exec/example.json')
 assert len(targets)==20
 assert cfg['experiment']['attempts_per_run']==1000


def test_fuzz4all_restores_native_autoprompt_scoring_and_batch_feedback(tmp_path,monkeypatch):
 import generators.fuzz4all_native as adapter
 cfg=config();cfg['generators']['fuzz4all']['batch_size']=1
 checks=[]
 def validate(cfg,code,identifier):checks.append(code);return {'result':'SAFE','message':'native syntax check'}
 monkeypatch.setattr(adapter,'validate',validate)
 class Client:
  model='exported-fixture'
  def __init__(self):self.calls=[]
  def generate(self,prompt,case,parameters=None):
   self.calls.append((prompt,case,parameters))
   text='Generate a complex short C program.' if parameters['max_output_tokens']==500 else 'Here is the program:\n```c\nint main(void){return 0;}\n```\nExplanation.'
   return text,[{'status':'SUCCESS','cost_cny':.01,'usage':{'prompt_tokens':1,'completion_tokens':1}}]
 client=Client();directory=tmp_path/'case';directory.mkdir()
 code,records,metadata=adapter.batch(cfg,client,'fuzz4all-r0-00000',1,directory,1)
 assert len(client.calls)==9 # 4 auto-prompts, 4 scored generations, 1 campaign sample
 assert len(checks)==5 and code.startswith('#include <stdlib.h>')
 auto=[p for p,c,params in client.calls if params['max_output_tokens']==500]
 assert all(p[0]['content']=='You are an auto-prompting tool' for p in auto)
 assert [params['temperature'] for p,c,params in client.calls if params['max_output_tokens']==500]==[0,1,1,1]
 assert metadata['native_standard']=='c2x'
 assert 'strictly conforming C11' not in str(client.calls)
 assert all(params.get('stop') for p,c,params in client.calls if params['max_output_tokens']==4096)
 state=load(tmp_path/'fuzz4all-r0-fuzz4all-state.json')
 assert state['prev_example'] and state['native_autoprompt']
 second=tmp_path/'second';second.mkdir()
 adapter.batch(cfg,client,'fuzz4all-r0-00001',2,second,1)
 assert len(client.calls)==10, 'Resume a native batch without repeating paid autoprompt scoring'
 assert state['prev_example'] in client.calls[-1][0][-1]['content']
 assert len(list((tmp_path/'fuzz4all-r0-native-fuzz4all').glob('*-validation-*.c')))==6


def test_featurefuzz_uses_two_stages_and_native_coverage_reward(tmp_path,monkeypatch):
 from types import SimpleNamespace
 import generators.featurefuzz_native as adapter
 cfg=config();cfg['generators']['featurefuzz']['batch_size']=2
 monkeypatch.setattr(adapter,'native_manifest',lambda _: {'total_sites':8,'image_id':'fixture'})
 class Box:
  counter=0
  def __init__(self,*a,**kw):pass
  def __enter__(self):return self
  def __exit__(self,*a):pass
  def run(self,*a,**kw):
   Box.counter+=1
   row={'coverage':base64.b64encode(zlib.compress(bytes([(1<<Box.counter)-1]))).decode(),'covered_sites':Box.counter,'total_sites':8,'exit_code':0}
   return {'exit_code':0,'timeout':False,'output_limited':False,'stdout':json.dumps(row),'stderr':''}
 monkeypatch.setattr(adapter,'Sandbox',Box)
 class Client:
  model='exported-fixture'
  def __init__(self):self.calls=[]
  def generate(self,messages,case,parameters=None):
   self.calls.append((messages,case,parameters))
   text='The loop combines unsigned arithmetic and indexing.' if 'feature-completion' in case else 'int main(){return 0;}'
   return text,[{'status':'SUCCESS','cost_cny':.01}]
 client=Client();directory=tmp_path/'case';directory.mkdir()
 code,requests,metadata=adapter.batch(cfg,client,'featurefuzz-r0-00000',1,directory,2)
 assert len(client.calls)==4 and Box.counter==2
 assert metadata['strategy']=='coverage_guided_feature' and metadata['native_language']=='c++20'
 state=load(tmp_path/'featurefuzz-r0-native-featurefuzz/state.json')
 assert len(state['pending_outputs'])==1 and len(state['new_features'])==2
 assert code=='int main(){return 0;}'
 assert 'strictly conforming C11' not in str(client.calls)
 assert all(params['temperature']==1 for _,_,params in client.calls)
 assert [(params['max_output_tokens'],params['timeout']) for _,case,params in client.calls if 'feature-completion' in case]==[(256,360)]*2


def test_whitefox_native_thompson_sampling_and_all_target_metadata(tmp_path):
 from generators.native_upstream import whitefox
 native=whitefox()
 assert native.BATCH_SIZE==10
 examples={'one':{'alpha':100,'beta':1},'two':{'alpha':1,'beta':100}}
 assert set(native.select_examples(examples,2,True))=={'one','two'}
 assert len(load(ROOT/'third_party/methods/WhiteFox/llvm-exec/example.json'))==20


def test_new_study_does_not_select_old_or_fixture_runs(tmp_path):
 sys.path.insert(0,str(ROOT/'scripts'))
 from evaluate_generated import select_latest
 for name,study,fixture in [('old','old-study',False),('fixture','native-study',True),('new','native-study',False)]:
  path=tmp_path/'results/runs'/name
  save(path/'manifest.json',{'study':study,'workflow':'generation-only','pilot':False,'fixture_only':fixture,'groups':['whitefox']})
  save(path/'generation-completed.json',{})
 assert select_latest(tmp_path,groups=['whitefox'],study='native-study')==[tmp_path/'results/runs/new']
