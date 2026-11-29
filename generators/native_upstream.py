"""Load audited upstream algorithms without importing unused local inference backends."""
import ast
import importlib
import sys
import types
from pathlib import Path
from pipeline.common import ROOT
UPSTREAM=ROOT/'third_party/methods'

def load_module(name,path,skip_imports=()):
    if name in sys.modules:return sys.modules[name]
    tree=ast.parse(Path(path).read_text(),filename=str(path))
    def omit(node):
        return (isinstance(node,ast.Import) and any(a.name in skip_imports for a in node.names)) or (isinstance(node,ast.ImportFrom) and node.module in skip_imports)
    tree.body=[n for n in tree.body if not omit(n)]
    module=types.ModuleType(name);module.__file__=str(path);sys.modules[name]=module
    exec(compile(tree,str(path),'exec'),module.__dict__)
    return module

def fuzz4all():
    root=UPSTREAM/'Fuzz4All';sys.path.insert(0,str(root))
    target=load_module('Fuzz4All.target.target',root/'Fuzz4All/target/target.py',('torch','Fuzz4All.model','Fuzz4All.util.api_request'))
    target.torch=types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda:None))
    c=load_module('Fuzz4All.target.C.C',root/'Fuzz4All/target/C/C.py',('torch',))
    return target,c

def whitefox():
    root=UPSTREAM/'WhiteFox/llvm-exec';sys.path.insert(0,str(root))
    module=load_module('whitefox_native_feedback',root/'feedback_loop.py',('executor','gen_prompt'))
    return module

class MeteredBatchModel:
    """Preserve logical native batches/prompts while routing each sample to exported API."""
    def __init__(self,client,case,records,default_parameters=None):
        self.client=client;self.case=case;self.records=records;self.parameters=default_parameters or {};self.calls=0
        self.eos=[]
    def generate(self,prompt,batch_size=1,temperature=1,max_length=1024,**kwargs):
        outputs=[]
        for index in range(batch_size):
            self.calls+=1
            text,rows=self.client.generate(prompt,f'{self.case}:native-batch-{self.calls}',
                parameters={**self.parameters,'temperature':temperature,'max_output_tokens':max_length,
                            **({'stop':self.eos} if self.eos else {})})
            self.records.extend(rows)
            if text is None:raise RuntimeError('Native batch API request failed; records retained; no repaired output substituted')
            outputs.append(text)
        return outputs
