"""Paper-era autoprompting, scored prompt selection, native batches and feedback."""
import copy
import json
import random
import re
import time
from pathlib import Path
from types import SimpleNamespace,MethodType
import yaml
from pipeline.common import ROOT,load,save,digest
from pipeline.sandbox import Sandbox,InfrastructureError
from .native_upstream import fuzz4all
from .fuzz4all_chat import Fuzz4AllChatModel

def validate(cfg,code,identifier):
    with Sandbox(cfg) as box:
        process=box.run(['python3','-c',(ROOT/'generators/native_validator_worker.py').read_text(),
            json.dumps({'code':code,'id':identifier,'compiler':cfg['generators']['fuzz4all'].get('target','/usr/bin/gcc')})],30)
    if process['exit_code'] or process['timeout'] or process['output_limited']:
        return {'result':'ERROR','process':process,'native_standard':'c2x'}
    try:result=json.loads(process['stdout'].splitlines()[-1])
    except (ValueError,IndexError):raise InfrastructureError('Native Fuzz4All validator returned malformed output')
    result['process']=process
    return result

def batch(cfg,client,case,seed,directory,remaining):
    state_path=directory.parent/(case.rsplit('-',1)[0]+'-fuzz4all-state.json')
    state=load(state_path) if state_path.exists() else {}
    if state.get('pending_outputs'):
        code=state['pending_outputs'].pop(0);save(state_path,state)
        return code,[],{'native_batch_reused':True,'native_batch_size':state['native_batch_size']}
    native,target_module=fuzz4all();records=[]
    settings=cfg['generators']['fuzz4all'];native_cfg=yaml.safe_load((ROOT/'third_party/methods/Fuzz4All'/settings['upstream_config']).read_text())
    params=native_cfg['llm'];bs=settings.get('batch_size',params['batch_size'])
    work=directory.parent/(case.rsplit('-',1)[0]+'-native-fuzz4all');work.mkdir(exist_ok=True)
    arguments=dict(language='c',timeout=5,folder=str(work),bs=bs,temperature=params['temperature'],
        max_length=params['max_length'],device='api',model_name=client.model,level=0,use_hw=False,no_input_prompt=False,
        prompt_strategy=native_cfg['fuzzing']['prompt_strategy'],target_name=settings.get('target','/usr/bin/gcc'),
        template='fuzzing_with_config_file',config_dict=copy.deepcopy(native_cfg))
    arguments['config_dict']['target']['path_documentation']=str(ROOT/'third_party/methods/Fuzz4All'/native_cfg['target']['path_documentation'])
    arguments['config_dict']['llm']['model_name']=client.model
    target=target_module.CTarget(**arguments)
    model=Fuzz4AllChatModel(client,case,records,work,settings.get('chat_max_output_tokens',4096))
    counter=[0];observations=[]
    def write(self,code):
        counter[0]+=1;path=work/f'{case}-validation-{counter[0]}.c';path.write_text(code);return str(path)
    def check(self,filename):
        result=validate(cfg,Path(filename).read_text(),f'{seed}_{counter[0]}');observations.append(result)
        return native.FResult[result['result']],result.get('message','')
    target.write_back_file=MethodType(write,target);target.validate_individual=MethodType(check,target)
    def create_config(config,messages,**kwargs):return {'messages':messages,**kwargs}
    def request_engine(config):
        text,rows=client.generate(config['messages'],case+':autoprompt',parameters={
            'max_output_tokens':config['max_tokens'],'temperature':config['temperature']})
        records.extend(rows)
        if text is None:raise RuntimeError('Fuzz4All autoprompt API failed')
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])
    old_factory=native.__dict__.get('make_model');old_create=native.__dict__.get('create_config');old_request=native.__dict__.get('request_engine')
    def make_model(**kwargs):
        model.eos=list(dict.fromkeys(['<|endoftext|>','###',*kwargs['eos']]))
        return model
    native.make_model=make_model;native.create_config=create_config;native.request_engine=request_engine
    random.seed(seed)
    try:
        target.initialize()  # Exact upstream 1 greedy + 3 sampled prompts, each scored on native batch.
    finally:
        native.make_model=old_factory;native.create_config=old_create;native.request_engine=old_request
    scores_path=work/'prompts/scores.txt'
    scores=[int(value) for value in re.findall(r'score:\s*(\d+)',scores_path.read_text())] if scores_path.exists() else []
    if (observations and not any(row['result']=='SAFE' for row in observations)) or (scores and max(scores)==0):
        save(work/(case+'-validation-history.json'),observations)
        raise RuntimeError('Fuzz4All autoprompt scoring produced zero compilable candidates; '
                           'stopping before the campaign. Inspect '+str(work/'prompts/scores.txt')+
                           ' and saved responses/validation history; no additional generation requests sent.')
    target.prompt=state.get('prompt',target.prompt);target.prev_example=state.get('prev_example')
    target.batch_size=min(bs,remaining)
    random.seed(seed)
    outputs=target.generate()
    if not outputs:raise RuntimeError('Fuzz4All native batch generation failed')
    prev=[]
    for index,code in enumerate(outputs):
        path=target.write_back_file(code);prev.append(target.validate_individual(path)[0:1]+(code,))
    target.update(prev=prev)  # Once per native batch, not after every generated sample.
    save(work/(case+'-validation-history.json'),observations)
    state={'prompt':target.prompt,'prev_example':target.prev_example,'pending_outputs':outputs[1:],'native_batch_size':len(outputs),
        'initial_prompt':target.initial_prompt,'native_autoprompt':True}
    save(state_path,state)
    return outputs[0],records,{'native_batch_reused':False,'native_batch_size':len(outputs),
        'autoprompt':'original greedy+3, native validity/uniqueness scoring','native_standard':'c2x',
        'target':settings['upstream_config'],'state_file':str(state_path),'prompt_selection_directory':str(work/'prompts'),
        'transport_adaptation':'chat output contract + C fence extraction; native prompts and feedback retained',
        'chat_max_output_tokens':model.max_output_tokens}
