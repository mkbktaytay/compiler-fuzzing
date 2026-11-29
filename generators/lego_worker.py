"""Run unchanged native LegoFuzz synthesizer inside the sandbox."""
import sys,random,json,shutil
from pathlib import Path
root=Path('/tools/methods/LegoFuzz')
sys.path[:0]=[str(root),str(root/'dbconstructor'),str(root/'dbconstructor/iogenerator'),'/tools/methods/python']
# The upstream package initializer eagerly imports the OFFLINE I/O compiler stack.
# Online synthesis only requires functioner/variable/profile; load those exact modules.
import types
for name, path in [('dbconstructor',root/'dbconstructor'),
                   ('dbconstructor.iogenerator',root/'dbconstructor/iogenerator'),
                   ('iogenerator',root/'dbconstructor/iogenerator')]:
    module=types.ModuleType(name);module.__path__=[str(path)];sys.modules[name]=module
from synthesize import Synthesizer,FunctionDB
random.seed(int(sys.argv[1]))
out=Path('/work/native');out.mkdir()
seed,products,used=Synthesizer(FunctionDB(sys.argv[2] if len(sys.argv)>2 else str(root/'functions.jsonl')),80,1,int(sys.argv[3]) if len(sys.argv)>3 else 10).synthesizer(out)
if not products: raise RuntimeError('Native synthesizer emitted no mutant')
shutil.copyfile(products[-1],out/'product.c')
(out/'provenance.json').write_text(json.dumps({'seed_function':seed,'products':[str(p) for p in products],'used_functions':used},default=str))
