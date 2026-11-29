"""Original feature completion, synthesis, coverage novelty and seed-queue update."""
import base64
from collections import deque
import copy
import json
from pathlib import Path
import random
from types import MethodType,SimpleNamespace
import zlib
import numpy as np
import yaml
from pipeline.common import ROOT,load,save,digest
from pipeline.sandbox import Sandbox,InfrastructureError
from .native_upstream import load_module

class Snapshot:
 def __init__(self,encoded,size):
  self.bytes=zlib.decompress(base64.b64decode(encoded)) if encoded else bytes((size+7)//8)
 def outperforms(self,other):
  return bool(np.any(np.frombuffer(self.bytes,dtype=np.uint8)&~np.frombuffer(other.bytes,dtype=np.uint8)))
 def get_covered_branches_count(self):return int(np.unpackbits(np.frombuffer(self.bytes,dtype=np.uint8)).sum())

class Sampler:
 def __init__(self,size):self.size=size;self.encoded=None
 def sample(self):return Snapshot(self.encoded,self.size)

class StageModel:
 def __init__(self,client,case,stage,records,settings):
  self.client=client;self.case=case;self.stage=stage;self.records=records;self.index=0
  self.parameters={key:settings[key] for key in ('temperature','top_p','presence_penalty','top_k','timeout') if key in settings}
  self.parameters.update(max_output_tokens=settings['max_tokens'])
  # Upstream omits temperature unless configured; its OpenAI-compatible default is 1.
  self.parameters.setdefault('temperature',1)
 def generate(self,messages_list):
  results=[]
  for messages in messages_list:
   self.index+=1
   text,requests=self.client.generate(messages,self.case+':'+self.stage+':'+str(self.index),parameters=self.parameters)
   self.records.extend(requests);results.append((text is not None,text))
  return results

def native_manifest(cfg):
 import importlib.util
 spec=importlib.util.spec_from_file_location('feature_native_preparation',ROOT/'scripts/prepare_feature_native.py')
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module.verify(cfg)

def batch(cfg,client,case,seed,directory,remaining):
 work=directory.parent/(case.rsplit('-',1)[0]+'-native-featurefuzz');work.mkdir(exist_ok=True)
 state_path=work/'state.json';state=load(state_path) if state_path.exists() else {'pending_outputs':[],'new_features':[],'coverage':None}
 if state['pending_outputs']:
  code=state['pending_outputs'].pop(0);save(state_path,state)
  return code,[],{'native_batch_reused':True,'strategy':'coverage_guided_feature'}
 manifest=native_manifest(cfg);records=[]
 save(work/'toolchain-manifest.json',manifest)
 import sys
 root=ROOT/'third_party/methods/FeatureFuzz';sys.path.insert(0,str(root))
 import FeatureFuzz.globals as g
 import FeatureFuzz.strategies.feature_strategy as feature
 # The upstream QwenAPI constructor is called with one argument by this strategy;
 # replacing only that transport factory also resolves its missing logger argument.
 native=load_module('FeatureFuzz.strategies.coverage_guided_feature_strategy',root/'FeatureFuzz/strategies/coverage_guided_feature_strategy.py',('FeatureFuzz.strategies.feedback.coverage',))
 settings=cfg['generators']['featurefuzz'];original=yaml.safe_load((root/'config/coverage_guided_feature_input_2_features_1.yml').read_text())
 strategy_cfg=copy.deepcopy(original['strategy']);strategy_cfg['feature_list_path']=str(root/settings['features'])
 strategy_cfg['total_branch']=manifest['total_sites'];strategy_cfg['gcc_afl_ins_path']='/native/install/bin/g++'
 strategy_cfg['recover_threads']=1
 g.CONFIG={'fuzzing':{'output_folder':str(work),'log_level':0},'strategy':strategy_cfg,'llm':original['llm']}
 sampler=Sampler(manifest['total_sites']);sampler.encoded=state['coverage']
 native.cov=SimpleNamespace(CoverageSampler=lambda count:sampler)
 main_model=StageModel(client,case,'program-generation',records,original['llm'])
 feature_model=StageModel(client,case,'feature-completion',records,strategy_cfg['feature_generation_llm'])
 previous_factory=feature.make_model;previous_qwen=native.QwenAPI
 feature.make_model=lambda logger:main_model;native.QwenAPI=lambda *args,**kwargs:feature_model
 try:strategy=native.CoverageGuidedFeatureStrategy(strategy_cfg)
 finally:feature.make_model=previous_factory;native.QwenAPI=previous_qwen
 strategy.new_features=deque(state['new_features']);strategy.pre_coverage=sampler.sample()
 feedback=[];compiled_cfg=copy.deepcopy(cfg);compiled_cfg['sandbox']['image']=manifest['image_id']
 compiled_cfg['_feature_native_dir']=settings['native_dir'];compiled_cfg['sandbox']['output_limit_bytes']=8*1024**2
 def compile_native(self,code):
  spec={'code':code,'coverage':sampler.encoded,'total_sites':manifest['total_sites']}
  with Sandbox(compiled_cfg) as box:
   process=box.run(['/opt/lego-python/bin/python','-c',(ROOT/'generators/feature_feedback_worker.py').read_text(),json.dumps(spec)],40)
  if process['exit_code'] or process['timeout'] or process['output_limited']:raise InfrastructureError('Native FeatureFuzz GCC coverage check failed: '+process.get('stderr','')[:400])
  result=json.loads(process['stdout'].splitlines()[-1]);sampler.encoded=result['coverage'];result['process']=process
  feedback.append({k:v for k,v in result.items() if k!='coverage'})
 strategy.compile=MethodType(compile_native,strategy)
 random.seed(seed)
 size=min(settings.get('batch_size',original['fuzzing']['batch_size']),remaining)
 features=strategy.combine(0,size,strategy.feature_list)
 cases=strategy.generate_by_feauters(features)
 # A published bug indexed completion responses as a compressed list. Stop rather
 # than silently mis-associate features after an API failure.
 if len(cases)!=len(features) or len(strategy.current_new_features)!=len(features):raise RuntimeError('FeatureFuzz native completion batch incomplete; refusing mismatched feedback')
 strategy.after_generation_cases(features,cases)
 outputs=[item[1] if item[0] and item[1] is not None else '' for item in cases]
 if not outputs:raise RuntimeError('Native FeatureFuzz emitted no output')
 state={'pending_outputs':outputs[1:],'new_features':list(strategy.new_features),'coverage':sampler.encoded,
        'total_sites':manifest['total_sites'],'native_strategy':'coverage_guided_feature'}
 save(state_path,state);save(work/(case+'-features.json'),{'combinations':features,'new_features':strategy.current_new_features,'feedback':feedback})
 return outputs[0],records,{'native_batch_reused':False,'strategy':'coverage_guided_feature',
     'batch_size':size,'coverage_sites':sampler.sample().get_covered_branches_count(),
     'feedback':'original after_generation_cases/run_fuzzing_and_add_to_seed_pool/select_features',
     'native_language':'c++20','state_file':str(state_path),
     'native_toolchain_manifest_sha256':digest(json.dumps(manifest,sort_keys=True))}
