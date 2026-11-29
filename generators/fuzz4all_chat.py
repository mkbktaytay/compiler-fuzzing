"""Explicit chat transport adaptation of Fuzz4All's native completion interface."""
import re
from pipeline.common import save, digest

SYSTEM = (
    'You generate C source code for compiler testing. The user supplies a code-completion '
    'prefix containing the original task, examples and instructions. Return only the C '
    'source continuation requested at the end of that prefix. Do not repeat the examples. '
    'Return a complete, short program with main, using the requested features. '
    'Do not include explanations, Markdown headings, code fences or compilation commands. '
    'Finish the program within the output budget. Do not invent standard-library APIs.'
)

def extract_continuation(answer):
    # A chat model may ignore the output contract. Extract the first C/untagged
    # block, including an unfinished block on length truncation, without repairing C.
    cursor=0
    while True:
        opening=re.search(r'^[ \t]*```([^\n`]*)\r?\n',answer[cursor:],re.M)
        if opening is None:break
        language=opening.group(1).strip().lower()
        rest=answer[cursor+opening.end():]
        closing=re.search(r'^[ \t]*```[ \t]*\r?$',rest,re.M)
        if language in ('','c','c11','c17','c23','c2x'):
            return (rest[:closing.start()] if closing else rest).strip()+'\n', 'c_fence'
        if closing is None:break
        cursor+=opening.end()+closing.end()
    return answer.strip()+'\n', 'raw'

class Fuzz4AllChatModel:
    def __init__(self,client,case,records,directory,max_output_tokens):
        self.client=client;self.case=case;self.records=records;self.directory=directory
        self.max_output_tokens=max_output_tokens;self.calls=0;self.eos=[]

    def generate(self,prompt,batch_size=1,temperature=1,max_length=1024,**kwargs):
        outputs=[]
        for _ in range(batch_size):
            self.calls+=1
            messages=[{'role':'system','content':SYSTEM},{'role':'user','content':prompt}]
            answer,rows=self.client.generate(messages,f'{self.case}:native-batch-{self.calls}',
                parameters={'temperature':temperature,'top_p':1,'max_output_tokens':self.max_output_tokens,
                            **({'stop':self.eos} if self.eos else {})})
            self.records.extend(rows)
            if answer is None:raise RuntimeError('Fuzz4All chat request failed; raw request ledger retained')
            code,extraction=extract_continuation(answer)
            # Retain both before the native clean/filter/validator sees the output.
            save(self.directory/f'{self.case}-response-{self.calls:04d}.json',{
                'raw_response':answer,'continuation':code,'extraction':extraction,
                'prompt_sha256':digest(prompt),'upstream_requested_length':max_length,
                'chat_max_output_tokens':self.max_output_tokens,
                'finish_reason':rows[-1].get('finish_reason') if rows else None})
            outputs.append(code)
        return outputs
