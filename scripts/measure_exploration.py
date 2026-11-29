#!/usr/bin/env python3
"""Archive exact uniqueness for all inputs; measure AST/pass proxies on deterministic samples."""
import argparse,collections,copy,json,random,re,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save,digest,inventory,now
from pipeline.sandbox import Sandbox,InfrastructureError
from pipeline.exploration import pass_activity
from pipeline.compiler import command
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--runs',nargs='+',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--sample-per-group',type=int,default=20,help='0 measures every candidate');a=p.parse_args()
out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
summary={};groups={}; cfg=None
for run in a.runs:
 m=load(run/'manifest.json')
 if cfg is None:cfg=copy.deepcopy(m['config']);image=m['image_id']
 if image!=m['image_id']:raise ValueError('Compare only the same compiler image')
 for path in sorted(run.glob('*/*/*/record.json')):
  r=load(path);g=r['generation'];group=r['generator']
  if g['status']!='GENERATED' or not g['source_files']:continue
  groups.setdefault(group,[]).append((path,r))
worker=(ROOT/'pipeline/exploration.py').read_text()
# Parse AST in-container to avoid transporting huge header trees.
worker+='''\nif __name__=='__main__':
 import sys
 ast=json.load(open(sys.argv[1]));print(json.dumps(ast_features(ast)))
'''
for group,entries in groups.items():
 hashes=[];normalized=[];locs=[]
 for path,r in entries:
  g=r['generation'];source=Path(g['source_dir'])
  hashes.append(digest(json.dumps({f:digest((source/f).read_bytes()) for f in g['source_files']},sort_keys=True)))
  text='\n'.join((source/f).read_text(errors='replace') for f in g['source_files'])
  # Lexical normalization only; never call this semantic equivalence.
  text=re.sub(r'/\*[\s\S]*?\*/|//[^\n]*','',text);normalized.append(digest(re.sub(r'\s+',' ',text).strip()))
  locs.append(len(text.splitlines()))
 chosen=entries if a.sample_per_group==0 else random.Random(20261126).sample(entries,min(a.sample_per_group,len(entries)))
 chosen=sorted(chosen,key=lambda x:x[1]['case_id'])
 summary[group]={'generated':len(entries),'unique_source_bundles':len(set(hashes)),
  'unique_lexically_normalized':len(set(normalized)),'exact_duplicate_rate':1-len(set(hashes))/len(hashes),
  'sample_size':len(chosen),'sampling':'uniform over all GENERATED candidates, deterministic seed 20261126, before validity filtering',
  'ast_status_counts':{},'pass_status_counts':{},'compiler_code_coverage':None,'llvm_pass_coverage_percent':None,
  'limitation':'no instrumented compiler supplied; AST shape and scheduled pass activity are proxies'}
 save(out/'summary.json',summary)
 for path,r in chosen:
  dest=out/group/(path.parents[2].name+'-'+r['case_id']+'.json')
  if dest.exists() and all(x.get('features',{}).get('feature_version')==2 for x in load(dest).get('asts',[])) and load(dest).get('asts'):continue
  g=r['generation'];row={'case_id':r['case_id'],'record':str(path.resolve()),'generator':group,'source_hash':g['source_hash'],
   'original_valid':r.get('evaluation',{}).get('valid'),'asts':[],'optimization':{},'timestamp':now()}
  try:
   assert inventory(g['source_dir'])==g['file_hashes']
   with Sandbox(cfg,g['source_dir']) as box:
    put=box.run(['python3','-c','from pathlib import Path;import sys;Path("/work/exploration.py").write_text(sys.argv[1])',worker],10)
    for f in g['source_files']:
     # Raise only output file allowance for AST JSON; no change to original experiments.
     cmd=['python3','-c',"import subprocess,sys; p=subprocess.run(sys.argv[1:],stdout=open('/work/ast.json','w'),stderr=open('/work/ast.err','w'));print(p.returncode)",
          *command(cfg,{**g,'source_files':[f]},box,'clang',['-Xclang','-ast-dump=json','-fsyntax-only'])]
     cr=box.run(cmd,30)
     row['asts'].append({'source':f,'process':cr})
     if cr['exit_code']==0 and cr['stdout'].strip()=='0':
      features=box.run(['python3','/work/exploration.py','/work/ast.json'],20)
      if features['exit_code']==0:row['asts'][-1]['features']=json.loads(features['stdout'])
      else:row['asts'][-1]['error']=features
    for opt in ('O2','O3'):
     activity=[]
     for i,f in enumerate(g['source_files']):
      cr=box.run(command(cfg,{**g,'source_files':[f]},box,'clang',['-'+opt,
       '-Xclang','-fdebug-pass-manager','-Rpass=.*','-Rpass-missed=.*','-c','-o','/work/explore.o']),30)
      activity.append({'source':f,'process':cr,'features':pass_activity(cr['stderr']) if cr['exit_code']==0 and not cr['output_limited'] else None})
     row['optimization'][opt]=activity
  except (InfrastructureError,AssertionError) as e:row['error']=str(e)
  row['feature_version']=2
  save(dest,row);print(group,r['case_id'],'measured',flush=True)
 # Aggregate only successfully observed data, count failures explicitly.
 rows=[load(f) for f in (out/group).glob('*.json')];shapes=[];passes=set();paths=set();ast_ok=pass_ok=0;node_kinds=set();edges=set()
 for row in rows:
  features=[x.get('features') for x in row['asts']]
  if features and all(features):
   ast_ok+=1;shapes.append(digest(json.dumps([f['structure_hash'] for f in features])))
   for feat in features:node_kinds.update(feat['node_counts']);edges.update(feat['edge_counts'])
  for opt,activities in row['optimization'].items():
   if activities and all(x['features'] for x in activities):
    pass_ok+=1;paths.add(digest(json.dumps([x['features']['pass_sequence_hash'] for x in activities])))
    for act in activities:passes.update(act['features']['pass_names'])
 summary[group].update(ast_success_cases=ast_ok,unique_ast_structures=len(set(shapes)),ast_node_kinds=len(node_kinds),ast_edge_kinds=len(edges),
  optimization_success_configurations=pass_ok,unique_scheduled_passes=len(passes),scheduled_pass_names=sorted(passes),unique_pass_sequences=len(paths))
 save(out/'summary.json',summary)
save(out/'measurement.json',{'image_id':image,'runs':[str(p.resolve()) for p in a.runs],'sample_per_group':a.sample_per_group,'tool':'Clang AST + new-pass-manager activity','actual_instrumented_coverage':False})
print(out)
