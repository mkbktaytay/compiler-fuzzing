"""Original LLVM target set, two LLM stages and native Thompson-sampling feedback."""
import json
from pathlib import Path
import random
import time
import numpy as np
from pipeline.common import ROOT,load,save,digest
from pipeline.sandbox import Sandbox,InfrastructureError
from .native_upstream import whitefox,load_module

STOPS=['<|endoftext|>','###','__output__ =','if __name__','"""',"'''",'# Model ends','# LLVM IR ends','# C++ Code ends']

# The published hint file mixes later signatures with LLVM 16 target lines.
# Resolve only these named signature changes; never omit a helper or a target.
LLVM16_SIGNATURES={
 'ADCEChanged AggressiveDeadCodeElimination::performDeadCodeElimination()':'bool AggressiveDeadCodeElimination::performDeadCodeElimination()',
 'ADCEChanged AggressiveDeadCodeElimination::removeDeadInstructions()':'bool AggressiveDeadCodeElimination::removeDeadInstructions()',
 'static bool runImpl(Function &F, const SimplifyQuery &SQ)':'static bool runImpl(Function &F, const SimplifyQuery &SQ,',
}

def analysis_functions(target,source,utils):
 functions=[];resolved=[]
 for function in target['functions']:
  signature=LLVM16_SIGNATURES.get(function,function)
  body=None
  for rel in target['source_files']:
   candidate=utils.extract_function_body(str(source/rel),signature)
   if candidate:body=candidate;break
  if not body:raise RuntimeError('Cannot extract original WhiteFox optimization function: '+function)
  functions.append(body);resolved.append({'hint':function,'source_signature':signature,'source_file':rel})
 return functions,resolved

def manifest(cfg):
 import importlib.util
 spec=importlib.util.spec_from_file_location('whitefox_native_preparation',ROOT/'scripts/prepare_whitefox_native.py')
 module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module.verify(cfg)

def trigger(cfg,code,entry,targets,out):
 cfg=dict(cfg);cfg['_whitefox_native_dir']=cfg['generators']['whitefox']['native_dir']
 worker='''import json,subprocess,sys
from pathlib import Path
s=json.loads(sys.argv[1]);p=Path('/work/test.cpp');p.write_text(s['code'])
clang=['/whitefox-native/install/bin/clang','--driver-mode=g++','-O0','-mllvm','--debug',str(p),'-S','-emit-llvm','-o','/work/test.ll']
a=subprocess.run(clang,capture_output=True,text=True,timeout=60)
b=subprocess.run(['/whitefox-native/install/bin/opt','--debug','-O3','/work/test.ll','-o','/work/test.bc'],capture_output=True,text=True,timeout=100) if a.returncode==0 else None
print(json.dumps({'compile_returncode':a.returncode,'compile_stderr':a.stderr,'opt_returncode':b.returncode if b else None,'opt_stderr':b.stderr if b else '', 'triggered':[e['key'] for e in s['targets'] if b and b.returncode==0 and e['target_line'] in b.stderr]}))
'''
 with Sandbox(cfg) as box:
  result=box.run(['python3','-c',worker,json.dumps({'code':code,'targets':targets})],165)
 if result['exit_code'] or result['timeout'] or result['output_limited']:
  row={'triggered':[],'status':'TRIGGER_CHECK_FAILED','process':result}
 else:
  row=json.loads(result['stdout']);row['status']='MEASURED';row['process']=result
 save(out,row);return row

def batch(cfg,client,case,seed,directory,remaining):
 work=directory.parent/(case.rsplit('-',1)[0]+'-native-whitefox');work.mkdir(exist_ok=True)
 state_path=work/'state.json';state=load(state_path) if state_path.exists() else {'pool':{},'round':0,'pending_outputs':[]}
 if state['pending_outputs']:
  item=state['pending_outputs'].pop(0);save(state_path,state)
  return item['code'],[],{'native_target':item['target'],'native_round':state['round'],'native_batch_reused':True}
 native=whitefox();utils=load_module('whitefox_original_utils',ROOT/'third_party/methods/WhiteFox/llvm-exec/utils.py')
 toolchain=manifest(cfg);targets=toolchain['targets'];source=Path(cfg['generators']['whitefox']['native_dir'])/'source'
 save(work/'toolchain-manifest.json',toolchain)
 records=[];requirements={}
 # Original source analysis is amortized: generate and persist one requirement per optimization target.
 for target in targets:
  path=work/'requirements'/(target['key']+'.txt')
  if path.exists():requirements[target['key']]=path.read_text();continue
  functions,resolved=analysis_functions(target,source,utils)
  template=(ROOT/'third_party/methods/WhiteFox/template-llvm/gpt4-src2mixnl-oneshot.txt').read_text()
  prompt=template.replace('{Passname}',target['pass']).replace('{target_line}',target['target_line']).replace('{source_llvm}','\n\n'.join(functions))
  save(work/'analysis-prompts'/(target['key']+'.json'),{'prompt':prompt,'sha256':digest(prompt),'target':target,'resolved_functions':resolved})
  messages=[{'role':'system','content':'You are a source code analyzer for LLVM.'},{'role':'user','content':prompt}]
  answer,rows=client.generate(messages,case+':source-analysis:'+target['key'],parameters={'temperature':0,'top_p':1,'max_output_tokens':512,'timeout':300})
  records.extend(rows)
  if answer is None:raise RuntimeError('WhiteFox source-analysis API failed; no precomputed requirement substituted')
  path.parent.mkdir(parents=True,exist_ok=True);path.write_text(answer);requirements[target['key']]=answer
 state['round']+=1;random.seed(seed);np.random.seed(seed)
 for target in targets:state['pool'].setdefault(target['key'],{})
 chosen,examples=native.sample_example_pool(state['pool'],3)
 statistics={'target_lines_triggered':{},'all_files':[],'grammatically correct':[],'grammatically uncorrect':[]}
 for target in targets:
  statistics[target['key']]=target['target_line'];statistics['target_lines_triggered'][target['target_line']]=[]
 outputs=[];bs=cfg['generators']['whitefox'].get('batch_size',10)
 for entry in targets:
  count=min(bs,remaining-len(outputs))
  if count<=0:break
  key=entry['key'];feedback=examples.get(key)
  name='template_starcoder_cpp_feedback.md' if feedback else 'template_starcoder_cpp_deadarg.md'
  template=(ROOT/'third_party/methods/WhiteFox/llvm-exec'/name).read_text()
  prompt=template.replace('{Description}',requirements[key])
  if feedback:
   example_text='\n'.join('# C++ Code begins\n\n```cpp\n'+example+'\n```\n# C++ Code ends\n' for example in feedback)
   prompt=prompt.replace('{Examples}',example_text)
  save(work/f'round-{state["round"]}'/(key+'-prompt.json'),{'prompt':prompt,'chosen_examples':chosen.get(key,[]),'target':entry})
  for index in range(count):
   answer,rows=client.generate(prompt,case+':generation:'+key+':'+str(index),parameters={'temperature':1,'top_p':1,'max_output_tokens':4096,'stop':STOPS})
   records.extend(rows)
   if answer is None:raise RuntimeError('WhiteFox generation API failed; partial native round retained')
   # Original completion outputs are raw C++; the original optional Markdown extractor handles chat fences.
   code=utils.extract_code_from_markdown(answer,'cpp') if '```cpp' in answer else answer
   cpp=work/f'round-{state["round"]}'/(key+f'-{index}.cpp');cpp.parent.mkdir(parents=True,exist_ok=True);cpp.write_text(code)
   ll=str(cpp.with_suffix('.ll'))
   observation=trigger(cfg,code,entry,targets,cpp.with_suffix('.trigger.json'))
   statistics['all_files'].append(ll)
   statistics['grammatically correct' if observation.get('compile_returncode')==0 and observation.get('opt_returncode')==0 else 'grammatically uncorrect'].append(ll)
   for target in targets:
    if target['key'] in observation['triggered']:statistics['target_lines_triggered'][target['target_line']].append(ll)
   outputs.append({'code':code,'target':key})
 # Preserve the original update rule and reward batch size, including cross-target discoveries.
 full=len(outputs)==len(targets)*bs
 if full:
  original=native.BATCH_SIZE;native.BATCH_SIZE=bs
  try:native.update_example_pool(state['pool'],statistics,chosen)
  finally:native.BATCH_SIZE=original
 state['pending_outputs']=outputs[1:]
 save(work/f'round-{state["round"]}'/'statistics.json',statistics)
 save(state_path,state)
 return outputs[0]['code'],records,{'native_target':outputs[0]['target'],'native_round':state['round'],'native_batch_reused':False,
  'feedback':'original select_examples/sample_example_pool/update_example_pool; real target-line LLVM_DEBUG probes',
  'target_count':len(targets),'full_native_round':full,'partial_round_feedback_updated':False if not full else None,
  'native_toolchain_manifest_sha256':digest(json.dumps(toolchain,sort_keys=True))}
