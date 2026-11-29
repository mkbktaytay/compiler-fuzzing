"""Exact native compiler checks in an isolated container, never on the host."""
import ast,json,sys,types
from pathlib import Path
spec=json.loads(sys.argv[1]);root=Path('/tools/methods/Fuzz4All')
sys.path.insert(0,str(root))
for name,path,skip in [('Fuzz4All.target.target',root/'Fuzz4All/target/target.py',{'torch','Fuzz4All.model','Fuzz4All.util.api_request','rich.progress'}),
                       ('Fuzz4All.target.C.C',root/'Fuzz4All/target/C/C.py',{'torch'})]:
 tree=ast.parse(path.read_text())
 tree.body=[n for n in tree.body if not ((isinstance(n,ast.Import) and any(a.name in skip for a in n.names)) or (isinstance(n,ast.ImportFrom) and n.module in skip))]
 module=types.ModuleType(name);module.__file__=str(path);sys.modules[name]=module
 exec(compile(tree,str(path),'exec'),module.__dict__)
from Fuzz4All.target.C.C import CTarget
out=Path('/work/input.c');out.write_text(spec['code'])
target=object.__new__(CTarget);target.CURRENT_TIME=spec['id'];target.target_name=spec['compiler']
result=target.validate_individual(str(out))
print(json.dumps({'result':result[0].name,'message':result[1] if len(result)>1 else '',
 'native_standard':'c2x','native_may_supply_missing_main':True}))
