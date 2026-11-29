import json
import pytest
from generators.fuzz4all_chat import extract_continuation, Fuzz4AllChatModel, SYSTEM
from pipeline.common import config


def test_fenced_chat_response_excludes_prose_and_shell_commands():
    answer='Compile this way:\n```sh\ncc demo.c\n```\nThe program:\n```c\nint main(void){return 0;}\n```\nExplanation.'
    code,kind=extract_continuation(answer)
    assert code=='int main(void){return 0;}\n' and kind=='c_fence'
    assert extract_continuation('int main(void){return 0;}')[0]==code


def test_truncation_is_recorded_without_repair_or_extra_api_call(tmp_path):
    class Client:
        def generate(self,messages,case,parameters):
            self.messages=messages;self.parameters=parameters
            return 'Explanation\n```c\nint main(void) {', [{'finish_reason':'length'}]
    client=Client();records=[]
    model=Fuzz4AllChatModel(client,'case',records,tmp_path,4096)
    code=model.generate('original native prefix',max_length=1024)
    assert code==['int main(void) {\n']
    assert client.messages==[{'role':'system','content':SYSTEM},{'role':'user','content':'original native prefix'}]
    assert client.parameters['max_output_tokens']==4096 and model.calls==1
    saved=json.loads(next(tmp_path.glob('*.json')).read_text())
    assert saved['finish_reason']=='length' and saved['upstream_requested_length']==1024
    assert saved['raw_response'].startswith('Explanation') and saved['continuation']==code[0]


def test_zero_autoprompt_scores_stop_before_campaign_and_cached_retry(tmp_path,monkeypatch):
    import generators.fuzz4all_native as adapter
    cfg=config();cfg['generators']['fuzz4all']['batch_size']=1
    monkeypatch.setattr(adapter,'validate',lambda *args: {'result':'FAILURE','message':'ordinary compile rejection'})
    class Client:
        model='fixture'
        calls=0
        def generate(self,prompt,case,parameters):
            self.calls+=1
            return ('Generate C.' if parameters['max_output_tokens']==500 else 'invalid source'),[]
    client=Client()
    for name in ('first','second'):
        directory=tmp_path/name;directory.mkdir()
        with pytest.raises(RuntimeError,match='zero compilable candidates'):
            adapter.batch(cfg,client,'fuzz4all-r0-00000',1,directory,1)
        assert client.calls==8, 'Zero-score prompt cache must not bypass the campaign stop or resend paid calls'
