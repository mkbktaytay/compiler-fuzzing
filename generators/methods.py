"""Native upstream algorithms; only provider transport and sandbox plumbing are replaced."""
import json
import os
import random
import sys
import time
from pathlib import Path
from pipeline.common import ROOT, digest, load, save
from pipeline.sandbox import Sandbox
from .base import finish
from .code import extract_c_code

METHODS = ('fuzz4all', 'whitefox', 'featurefuzz', 'legofuzz')
API_METHODS = {'fuzz4all', 'whitefox', 'featurefuzz', 'legofuzz'}
GROUPS = ('csmith', 'yarpgen', *METHODS)
UPSTREAM = ROOT / 'third_party/methods'

def preflight(groups):
    names = set(groups) & set(METHODS)
    snapshot = load(UPSTREAM/'manifest.json') if names else {}
    for name in set(groups) & set(METHODS):
        native = {'fuzz4all':'Fuzz4All','whitefox':'WhiteFox','featurefuzz':'FeatureFuzz','legofuzz':'LegoFuzz'}[name]
        if not (UPSTREAM / native).is_dir() or native not in snapshot:
            raise RuntimeError('Missing pinned upstream snapshot: '+native)
        spec=snapshot[native]
        for rel,sha in spec['files'].items():
            path=UPSTREAM/native/rel
            if not path.exists() or digest(path.read_bytes()) != sha:
                raise RuntimeError('Changed pinned upstream resource: '+str(path))

def generate(tool, case_id, seed, output_dir, cfg, client):
    directory=Path(output_dir)
    (directory/'source').mkdir(parents=True,exist_ok=False)
    started=time.monotonic()
    pin=load(UPSTREAM/'manifest.json')[{'fuzz4all':'Fuzz4All','whitefox':'WhiteFox','featurefuzz':'FeatureFuzz','legofuzz':'LegoFuzz'}[tool]]
    provenance={'upstream_snapshot_sha256':digest(json.dumps(pin,sort_keys=True)),'upstream_commit':pin['commit'],'repository':pin['repository'],
                'adaptation':'exported API provider + isolated execution; native method prompts and feedback preserved'}
    if tool=='legofuzz':
        import copy
        online_cfg=copy.deepcopy(cfg)
        database=cfg.get('_lego_database')
        if cfg['generators']['legofuzz'].get('mode','full')=='full' and not database:
            raise RuntimeError('LegoFuzz requires its newly generated offline database; bundled fallback disabled')
        if database:online_cfg['_lego_database_dir']=database['database_dir']
        with Sandbox(online_cfg) as box:
            r=box.run(['python3','-c',(ROOT/'generators/lego_worker.py').read_text(),str(seed),'/lego-db/functions.jsonl' if database else '/tools/methods/LegoFuzz/functions.jsonl',str(cfg['generators']['legofuzz']['iterations'])],cfg['experiment']['generation_timeout'])
            box.copy_out('/work/native',directory/'native')
        product=directory/'native/product.c'
        if product.exists():
            (directory/'source/test.c').write_bytes(product.read_bytes())
            import shutil
            shutil.copytree(ROOT/'third_party/install/csmith/include',directory/'source/runtime')
        return finish(directory,tool,seed,started,{'status':'GENERATED' if product.exists() and r['exit_code']==0 and not r['timeout'] and not r['output_limited'] else 'GENERATION_ERROR',
            'process':r,'api_requests':0,'api_cost_cny':None,'cost_applicability':'offline cost recorded once in offline/summary.json; online API cost zero' if database else 'bundled fixture only; offline cost unknown',
            'database_sha256':database['database_sha256'] if database else digest((UPSTREAM/'LegoFuzz/functions.jsonl').read_bytes()),
            'offline_manifest':database.get('identity') if database else None,**{**provenance,'adaptation':'native synthesis from newly built LLM database' if database else 'explicit bundled fixture'}})
    if tool=='fuzz4all':
        from .fuzz4all_native import batch
        language='c2x';filename='test.c'
    elif tool=='whitefox':
        from .whitefox_native import batch
        language='gnu++17';filename='test.cpp'
    else:
        from .featurefuzz_native import batch
        language='c++20';filename='test.cpp'
    code,requests,native_metadata=batch(cfg,client,case_id,seed,directory,cfg.get('_remaining_attempts',1))
    (directory/'source'/filename).write_text(code)
    costs=[r.get('cost_cny') for r in requests]
    return finish(directory,tool,seed,started,{'status':'GENERATED' if code.strip() else 'INVALID_RESPONSE',
        'language':language,'observe_exit_status':tool=='whitefox','model':client.model,'requests':requests,
        'api_requests':len(requests),'usage':[r.get('usage') for r in requests if r['status']=='SUCCESS'],
        'api_cost_cny':sum(costs) if all(c is not None for c in costs) else None,
        'known_api_cost_cny':sum(c for c in costs if c is not None),**provenance,**native_metadata})
