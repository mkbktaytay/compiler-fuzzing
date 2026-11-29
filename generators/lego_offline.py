"""LegoFuzz's full offline-to-online workflow, with one audited database per run/repetition."""
import ast
import copy
import json
import os
from pathlib import Path
import re
import threading
import time
from types import SimpleNamespace
import yaml
from pipeline.common import ROOT,load,save,digest,inventory,now
from pipeline.sandbox import Sandbox,InfrastructureError
from generators.api_client import RequestLimit

UPSTREAM=ROOT/'third_party/methods/LegoFuzz'


def native_manifest(cfg):
    import importlib.util
    spec=importlib.util.spec_from_file_location('lego_preparation',ROOT/'scripts/prepare_lego_native.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.native_identity(cfg)


def original_conversion():
    """Compile only the native function; avoid executing upstream provider setup or 100 threads."""
    tree=ast.parse((UPSTREAM/'llmgenerator/generate.py').read_text())
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='process_single_item')
    settings=yaml.safe_load((UPSTREAM/'llmgenerator/config/config.yaml').read_text())
    scope={'os':os,'re':re,'time':time,'count':0,'count_lock':threading.Lock(),
        'stop_event':threading.Event(),'PROMPT_CODE':settings['PROMPT_CODE']}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'upstream/LegoFuzz/process_single_item','exec'),scope)
    return scope['process_single_item'],settings


def corpus_entries(cfg,count):
    settings=cfg['generators']['legofuzz'];root=Path(settings['corpus_dir'])
    expected=load(ROOT/settings['corpus_manifest'])
    files=[]
    for item in expected['files'][:count]:
        file=root/item['path']
        if not file.is_file():raise RuntimeError('Missing LegoFuzz real-code corpus; run scripts/prepare_lego_native.py')
        import hashlib
        data=file.read_bytes()
        if hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()!=item['git_blob']:
            raise RuntimeError('Changed LegoFuzz corpus file: '+str(file))
        files.append((file,{**item,'sha256':digest(data)}))
    if len(files)<count:raise ValueError('offline_attempts exceeds fixed corpus size; provide a larger audited corpus manifest')
    return files


def ready_database(path):
    db=Path(path)
    if not db.is_file() or not db.stat().st_size:raise RuntimeError('LegoFuzz offline database is empty; no bundled fallback')
    rows=[json.loads(line) for line in db.read_text().splitlines() if line.strip()]
    usable=[r for r in rows if r.get('io_list') and r.get('profile') and r.get('alive_tags')]
    if not usable:raise RuntimeError('No profiled live functions survived offline screening; no bundled fallback')
    return {'database_functions':len(rows),'usable_profiled_functions':len(usable),'database_sha256':digest(db.read_bytes())}


def prepare(cfg,client,run,group_dir,seed):
    """No repair/resampling on invalid output. Resume known results without repeating paid calls."""
    settings=cfg['generators']['legofuzz'];mode=settings.get('mode','full')
    if mode=='bundled':return None
    if mode!='full':raise ValueError('Unsupported LegoFuzz mode')
    out=Path(group_dir)/'offline';summary_path=out/'summary.json'
    out.mkdir(parents=True,exist_ok=True)
    native=native_manifest(cfg);count=settings['offline_attempts'];files=corpus_entries(cfg,count)
    expected={'native':native,'settings':settings,'model':client.model,'base_url':client.base_url,
        'seed':seed,'corpus':[item for _,item in files],
        'prompt_config_sha256':digest((UPSTREAM/'llmgenerator/config/config.yaml').read_bytes())}
    identity=digest(json.dumps(expected,sort_keys=True))
    if summary_path.exists():
        summary=load(summary_path)
        if summary['identity']!=identity:raise ValueError('LegoFuzz offline workflow changed during resume')
        verified=ready_database(out/'database/functions.jsonl')
        if verified['database_sha256']!=summary['database_sha256'] or inventory(out/'database')!=summary['database_artifact_hashes']:
            raise RuntimeError('LegoFuzz offline database changed after construction')
        return summary
    save(out/'manifest.json',{**expected,'identity':identity,'created':now(),
        'upstream_phase_order':['LLM real-code conversion','native extraction','native I/O & sanitizer validation','native profiling','native name deduplication','online synthesis'],
        'deviations':['DeepSeek-V4.1-Flash transport instead of fixed paper model','bounded audited corpus subset and sequential requests','LLVM 18.1.3 (upstream requires >=18)','optional TypeSanitizer/CompCert absent, as supported by upstream']})
    started=time.monotonic();convert,prompt_settings=original_conversion()
    generated=out/'generated';generated.mkdir(exist_ok=True)
    attempt_rows=[]
    for index,(file,item) in enumerate(files):
        case=f'legofuzz-offline-r{Path(group_dir).name.removeprefix("rep-")}-{index:05d}'
        record=out/'requests'/f'{index:05d}.json';pending=record.with_suffix('.pending.json')
        prompt=prompt_settings['PROMPT_CODE'].format(code_snippet=file.read_text())
        messages=[{'role':'system','content':prompt_settings['PROMPT_ROLE']},{'role':'user','content':prompt}]
        if record.exists():attempt_rows.append(load(record));continue
        if pending.exists():
            row={'case_id':case,'status':'INTERRUPTED','api_cost_cny':None,'known_api_cost_cny':0,'api_requests':None,
                'seconds':0,'source':item,'generated_file':None,'requests':[],'unknown_billing':True}
            save(record,row);attempt_rows.append(row);continue
        save(pending,{'case_id':case,'started':now(),'source':item})
        save(out/'prompts'/f'{index:05d}.json',{'messages':messages,'sha256':digest(json.dumps(messages))})
        calls=[];response_text=None;tick=time.monotonic()
        class Bridge:
            def create_chat_completion(self,queries):
                nonlocal response_text
                actual=[{'role':'system','content':prompt_settings['PROMPT_ROLE']},*[
                    {'role':'user' if i%2==0 else 'assistant','content':q} for i,q in enumerate(queries)]]
                response_text,rows=client.generate(actual,case,parameters=settings['api_parameters'])
                calls.extend(rows)
                if response_text is None:return None
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=response_text))])
        # Native count starts at zero for each unique attempt folder, retaining its fenced-code extraction exactly.
        folder=out/'conversion'/f'{index:05d}';folder.mkdir(parents=True,exist_ok=True)
        info=convert(str(file),str(folder),Bridge(),None)
        if response_text is not None:(out/'requests'/f'{index:05d}-response.txt').write_text(response_text)
        product=folder/'1.c'
        if product.is_file():
            target=generated/f'{index:05d}.c';target.write_bytes(product.read_bytes())
        costs=[c.get('cost_cny') for c in calls]
        row={'case_id':case,'status':'GENERATED' if info else 'API_ERROR' if response_text is None else 'INVALID_RESPONSE',
            'seconds':time.monotonic()-tick,'source':item,'generated_file':str(target) if product.is_file() else None,
            'api_requests':len(calls),'requests':calls,'api_cost_cny':sum(costs) if costs and all(c is not None for c in costs) else None,
            'known_api_cost_cny':sum(c for c in costs if c is not None)}
        save(record,row);attempt_rows.append(row)
        # A fresh native scope avoids filename counters depending on invalid-response history.
        convert,_=original_conversion()
        print('LEGO OFFLINE',index+1,'/',count,row['status'],flush=True)
    if not list(generated.glob('*.c')):raise RuntimeError('No LLM functions survived the original fenced-code parser; see offline/requests; no fallback')
    stage_cfg=copy.deepcopy(cfg);stage_cfg['sandbox']['image']=native['image_id'];stage_cfg['sandbox']['memory']='2g'
    stage_cfg['sandbox']['tmpfs_mb']=512;stage_cfg['_lego_native_dir']=settings['native_dir']
    stages=[]
    with Sandbox(stage_cfg,out) as box:
        for name in ('extract','io','profile','dedup'):
            spec={'stage':name,'seed':seed,'workers':settings['workers'],'io_pairs':settings['io_pairs']}
            print('LEGO OFFLINE native',name,flush=True)
            result=box.run(['/opt/lego-python/bin/python','-c',(ROOT/'generators/lego_offline_worker.py').read_text(),json.dumps(spec)],settings['stage_timeout'])
            stages.append({'stage':name,'process':result})
            save(out/'native-stages.json',stages)
            box.copy_out('/work/artifacts',out/'database')
            if result['exit_code'] or result['timeout'] or result['output_limited']:
                raise RuntimeError('Native LegoFuzz '+name+' failed; inspect '+str(out/'native-stages.json'))
            expected_file={'extract':'extracted.jsonl','io':'with-io.jsonl','profile':'profiled.jsonl','dedup':'functions.jsonl'}[name]
            if not (out/'database'/expected_file).stat().st_size:
                raise RuntimeError('All functions filtered at LegoFuzz '+name+' stage; no bundled fallback')
    accepted=ready_database(out/'database/functions.jsonl')
    costs=[r['api_cost_cny'] for r in attempt_rows]
    known=sum(r['known_api_cost_cny'] for r in attempt_rows)
    summary={'identity':identity,'status':'COMPLETE','offline_attempts':len(attempt_rows),
        'generated_function_files':sum(r['status']=='GENERATED' for r in attempt_rows),
        'api_cost_cny':sum(costs) if costs and all(c is not None for c in costs) else None,'known_api_cost_cny':known,
        'api_requests':sum(r.get('api_requests') or 0 for r in attempt_rows),
        'usage':[req.get('usage') for r in attempt_rows for req in r['requests'] if req['status']=='SUCCESS'],
        'seconds':sum(r['seconds'] for r in attempt_rows)+sum(s['process'].get('seconds',0) for s in stages),'offline_wall_seconds_current_invocation':time.monotonic()-started,'native_cpu_seconds':sum(s['process'].get('cpu_seconds',0) for s in stages),
        'database_dir':str((out/'database').resolve()),'database_artifact_hashes':inventory(out/'database'),
        'model':client.model,'upstream_commit':native['commit'],**accepted}
    save(summary_path,summary)
    print('LEGO OFFLINE READY',accepted['usable_profiled_functions'],'profiled functions; API CNY',summary['api_cost_cny'],flush=True)
    return summary
