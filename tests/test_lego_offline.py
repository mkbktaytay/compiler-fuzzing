import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
import pytest
from generators.lego_offline import original_conversion,ready_database
from pipeline.common import config,save

def test_original_conversion_keeps_native_prompt_and_fenced_parser(tmp_path):
 source=tmp_path/'input.c';source.write_text('unsigned f(unsigned x){return x+1;}')
 out=tmp_path/'generated';out.mkdir()
 convert,settings=original_conversion()
 class Client:
  def __init__(self,content):self.content=content;self.queries=[]
  def create_chat_completion(self,messages):
   self.queries.append(messages)
   return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))])
 client=Client('```c\nunsigned transformed(unsigned a){return a+1;}\n```')
 result=convert(str(source),str(out),client,None)
 assert result and (out/'1.c').read_text().startswith('unsigned transformed')
 assert client.queries[0]==[settings['PROMPT_CODE'].format(code_snippet=source.read_text())]
 convert,_=original_conversion()
 assert convert(str(source),str(out),Client('unsigned unfenced(unsigned a){return a;}'),None) is None

def test_empty_or_unprofiled_database_never_falls_back(tmp_path):
 p=tmp_path/'functions.jsonl';p.write_text('')
 with pytest.raises(RuntimeError,match='empty'):ready_database(p)
 p.write_text(json.dumps({'io_list':[[['1'],'2']],'profile':{},'alive_tags':[]})+'\n')
 with pytest.raises(RuntimeError,match='No profiled'):ready_database(p)
 p.write_text(json.dumps({'io_list':[[['1'],'2']],'profile':{'1':{}},'alive_tags':[1]})+'\n')
 assert ready_database(p)['usable_profiled_functions']==1

def test_default_lego_requires_complete_offline_workflow():
 cfg=config();settings=cfg['generators']['legofuzz']
 assert settings['mode']=='full' and settings['offline_attempts']==100
 assert settings['io_pairs']==5 and settings['iterations']==10
 assert settings['api_parameters']=={'max_output_tokens':512,'temperature':.7,'top_p':.7,'stop':['</s>','[INST]']}
 assert cfg['experiment']['attempts_per_run']==1000
 assert cfg['llm']['max_requests']>=2*(1000*4+settings['offline_attempts'])
