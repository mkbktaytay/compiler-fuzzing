#!/usr/bin/env python3
"""Six fixed-attempt groups, or a generation-time-budget supplement."""
import argparse
import copy
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from pipeline.common import ROOT, append, config, digest, inventory, load, now, save
from pipeline.sandbox import Sandbox, InfrastructureError, ContainerOOM
from pipeline.differential import evaluate
from pipeline.reproducer import reproduce
from pipeline.deduplicator import group_signature
from generators import csmith_generator, yarpgen_generator
from generators.api_client import APIClient, RequestLimit
from generators.methods import GROUPS, METHODS, API_METHODS, generate as generate_method, preflight as methods_preflight


def environment(cfg):
    image_id = Sandbox._call(['docker', 'image', 'inspect', '--format', '{{.Id}}', cfg['sandbox']['image']]).strip()
    with Sandbox(cfg) as box:
        versions = {name: box.run([spec['path'], '--version'], 10)['stdout'] for name, spec in cfg['compilers'].items()}
        reduction = box.run(['creduce', '--version'], 10)
        if cfg.get('measurement',{}).get('enabled') and 'version 18.1.3' not in versions['clang']:
            raise InfrastructureError('This study requires Clang 18.1.3')
        target = box.run(['uname','-m'],5)['stdout'].strip()
        if cfg.get('measurement',{}).get('enabled') and target!='x86_64':
            raise InfrastructureError('This study requires x86-64')
        probes = {'architecture':target, 'uid': box.run(['id', '-u'], 5)['stdout'],
                  'network': Sandbox._call(['docker', 'inspect', '--format', '{{.HostConfig.NetworkMode}}', box.name]).strip()}
        if probes['uid'].strip() == '0' or probes['network'] != 'none':
            raise InfrastructureError('Isolation preflight failed')
        from pipeline.fuzz4all_environment import check as check_c23
        probes['c23']=check_c23(cfg,box)
        probe_source = '#include <stdio.h>\nint main(void){puts("probe");return 0;}\n'
        box.run(['python3', '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])', '/work/probe.c', probe_source], 5)
        for compiler, spec in cfg['compilers'].items():
            check = box.run([spec['path'], '-std=c11', '-fsanitize=undefined', '-fno-sanitize-recover=all', '/work/probe.c', '-o', '/work/probe'], 10)
            if check['exit_code'] or check['timeout']:
                raise InfrastructureError('UBSan compiler preflight failed for ' + compiler + ': ' + check['stderr'])
            check = box.run(['/work/probe'], 5)
            if check['exit_code'] or check['stdout'] != 'probe\n':
                raise InfrastructureError('UBSan executable preflight failed for ' + compiler)
        tools = {}
        for tool in ('csmith', 'yarpgen'):
            spec = cfg['generators'][tool]
            version = box.run([spec['executable'], '--version'], 10)
            sha = box.run(['sha256sum', spec['executable']], 10)
            if version['exit_code'] or sha['exit_code']:
                raise InfrastructureError('Generator missing or incompatible: ' + tool)
            imported_path = ROOT / 'logs/imported-generators.json'
            if imported_path.exists():
                imported = load(imported_path).get(tool)
                if imported and imported['binary_sha256'] != sha['stdout'].split()[0]:
                    raise InfrastructureError('Imported generator binary changed: ' + tool)
            tools[tool] = {'commit': spec['commit'], 'version': version['stdout'] + version['stderr'],
                           'executable_sha256': sha['stdout'].split()[0]}
    from pipeline.measurement import environment as measurement_environment
    measured = measurement_environment(cfg)
    return {'measurement_environment': measured, 'image_id': image_id, 'compiler_versions': versions, 'creduce': reduction['stdout'],
            'host': platform.platform(), 'isolation': probes, 'generator_versions': tools}


def source_identity():
    paths = [p for sub in ('pipeline', 'generators', 'scripts', 'prompts', 'docker', 'native', 'third_party/methods')
             for p in (ROOT / sub).rglob('*') if p.is_file() and '__pycache__' not in p.parts and
             (p.suffix in ('.py', '.txt', '.sh', '.c', '.Dockerfile') or sub == 'third_party/methods')]
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in sorted(paths)}


def evaluate_records(run_dir, cfg, group_dir):
    for path in sorted(group_dir.glob('*/record.json')):
        record = load(path)
        if 'evaluation' in record:
            continue
        generation = record['generation']
        if generation['status'] != 'GENERATED' or not generation['source_files']:
            record['status'] = generation['status']
            save(path, record)
            continue
        if inventory(generation['source_dir']) != generation['file_hashes']:
            raise ValueError('Generated source changed: ' + record['case_id'])
        try:
            start = time.monotonic()
            with Sandbox(cfg, generation['source_dir']) as box:
                result = evaluate(cfg, generation, box)
                result = reproduce(cfg, generation, result, path.parent, box)
            for failure in result['failures']:
                failure['failure_group'] = group_signature(failure, result)
            record.update(evaluation=result, evaluation_seconds=time.monotonic()-start,
                          status='VALID' if result['valid'] else 'UNDETERMINED_COMPILER_FAILURE' if any(f['type'] in ('COMPILER_CRASH','COMPILE_TIMEOUT') for f in result['failures']) else 'INVALID')
        except ContainerOOM as exc:
            result = {'valid': False, 'syntax_valid': False, 'sanitizer_clean': False,
                      'syntax': {}, 'sanitizer': {}, 'matrix': {}, 'failures': [],
                      'resource_reason': 'CONTAINER_OOM', 'evaluation_complete': False}
            record.update(evaluation=result, evaluation_seconds=time.monotonic()-start,
                          status='RESOURCE_LIMIT', resource_reason='CONTAINER_OOM')
            save(path.parent / 'evaluation-resource-error.json',
                 {'reason': 'CONTAINER_OOM', 'error': str(exc), 'time': now()})
        except InfrastructureError as exc:
            save(path.parent / 'evaluation-infrastructure-error.json', {'error': str(exc), 'time': now()})
            raise
        save(path, record)
        append(run_dir / 'observations.jsonl', record)
        bucket = 'valid' if result['valid'] else 'unresolved' if record['status']=='UNDETERMINED_COMPILER_FAILURE' else 'invalid'
        save(ROOT / 'data' / bucket / run_dir.name / (record['case_id']+'.json'),
             {'record': str(path), 'source': generation['source_dir'], 'status': record['status']})
        if result['failures']:
            save(ROOT / 'data/failures' / run_dir.name / record['case_id'] / 'metadata.json',
                 {'record': str(path), 'failures': result['failures']})
        print(record['case_id'], record['status'], 'candidates', len(result['failures']), flush=True)


def run(args):
    load_dotenv(ROOT / '.env', override=False)
    cfg = config(args.config)
    groups = args.generators
    methods_preflight(groups)
    repetitions = 1 if args.pilot else cfg['experiment']['repetitions']
    attempts = args.attempts or (cfg['experiment']['pilot_attempts'] if args.pilot else cfg['experiment']['attempts_per_run'])
    if args.max_requests is not None and args.max_requests < 1:
        raise ValueError('Positive API request cap required')
    if attempts < 1 or args.seconds <= 0:
        raise ValueError('Positive attempts and generation budget required')
    if args.resume:
        run_dir = Path(args.resume).resolve()
        manifest = load(run_dir / 'manifest.json')
        if manifest['source_identity'] != source_identity():
            raise ValueError('Framework changed; start a new run rather than mixing versions')
        expected_cfg = copy.deepcopy(cfg)
        expected_cfg['sandbox']['image'] = manifest['config']['sandbox']['image']
        if expected_cfg != manifest['config']:
            raise ValueError('Configuration changed; restore original config before resuming')
        groups, repetitions, attempts = manifest['groups'], manifest['repetitions'], manifest['attempts']
        cfg = manifest['config']; args.mode = manifest['mode']; args.seconds = manifest['seconds']
        args.pilot = manifest['pilot']
        current = environment(cfg)
        if current['image_id'] != manifest['image_id']:
            raise ValueError('Compiler image changed')
    else:
        stamp = time.strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8]
        run_dir = ROOT / 'results/runs' / stamp
        run_dir.mkdir(parents=True, exist_ok=False)
        env = environment(cfg)
        cfg['sandbox']['image'] = env['image_id']
        manifest = {'schema': 1, 'study': cfg['experiment']['name'], 'run_id': stamp,
            'created': now(), 'groups': groups, 'repetitions': repetitions, 'attempts': attempts,
            'pilot': args.pilot, 'mode': args.mode, 'seconds': args.seconds,
            'workflow': 'generation-only' if args.generation_only else 'combined',
            'config': cfg, 'source_identity': source_identity(), **env,
            'api_model': os.getenv('LLM_MODEL') or os.getenv(cfg['llm']['model_env']) or os.getenv('OPENAI_MODEL') or cfg['llm']['default_model'],
            'api_base_url': os.getenv('LLM_BASE_URL'),
            'prompt_sha256': digest((ROOT / cfg['llm']['prompt']).read_bytes()),
            'pricing_cny_per_million': cfg['llm']['pricing_cny_per_million'],
            'coverage': 'not measured; no instrumented compiler',
            'oracle_scope': 'candidate differences only; UBSan clean does not prove defined semantics'}
        save(run_dir / 'manifest.json', manifest)
    print('RUN:', run_dir, flush=True)
    ledger = run_dir / 'api-requests.jsonl'
    client = None
    if set(groups) & API_METHODS:
        max_requests = args.max_requests or cfg['llm']['max_requests']
        client = APIClient(cfg['llm'], ledger, max_requests)
        if ledger.exists():
            prior = [json.loads(line) for line in ledger.read_text().splitlines()]
            client.requests = len(prior)
            client.total_known = sum(r.get('cost_cny') or 0 for r in prior)
        if args.resume and client.base_url != manifest.get('api_base_url', client.base_url):
            raise ValueError('API endpoint changed during resume')
        if client.model != manifest['api_model']:
            raise ValueError('API model changed during resume')
    # Lock one run before generation. An interrupted pending API attempt is never silently resent.
    import fcntl
    lock = (run_dir / 'run.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    for group in groups:
        for rep in range(repetitions):
            group_dir = run_dir / group / f'rep-{rep}'
            group_dir.mkdir(parents=True, exist_ok=True)
            state_path = group_dir / 'generation-state.json'
            state = load(state_path) if state_path.exists() else {'seconds': 0, 'next_index': 0, 'complete': False}
            group_cfg = cfg
            if group=='legofuzz':
                from generators.lego_offline import prepare as prepare_lego
                offline=prepare_lego(cfg,client,run_dir,group_dir,cfg['experiment']['seeds'][rep])
                group_cfg=copy.deepcopy(cfg);group_cfg['_lego_database']=offline
            index = 0
            while not state['complete']:
                if (args.mode == 'attempts' and index >= attempts) or (args.mode == 'time' and state['seconds'] >= args.seconds):
                    state['complete'] = True; save(state_path, state); break
                case_id = f'{group}-r{rep}-{index:05d}'
                case = group_dir / case_id
                case.mkdir(exist_ok=True)
                record_path = case / 'record.json'
                if record_path.exists():
                    index += 1
                    continue
                source = ROOT / 'data/generated' / run_dir.name / case_id
                source.mkdir(parents=True, exist_ok=True)
                seed = cfg['experiment']['seeds'][rep] + index
                pending = case / 'pending.json'
                started = time.monotonic()
                if (source / 'generation.json').exists():
                    generation = load(source / 'generation.json')
                elif pending.exists():
                    # Preserve partial files and mark unknown billing, do not duplicate a paid call.
                    generation = {'generator': group, 'seed': seed, 'status': 'INTERRUPTED',
                        'source_dir': str(source / 'source'), 'source_files': [], 'generation_seconds': 0,
                        'api_cost_cny': None, 'api_requests': None}
                else:
                    save(pending, {'case_id': case_id, 'started': now()})
                    try:
                        if group in METHODS:
                            candidate_cfg=copy.deepcopy(group_cfg)
                            candidate_cfg['_remaining_attempts']=attempts-index if args.mode=='attempts' else 1000
                            generation = generate_method(group, case_id, seed, source, candidate_cfg, client)
                        else:
                            adapter = csmith_generator if group == 'csmith' else yarpgen_generator
                            generation = adapter.generate(case_id, seed, source, cfg)
                    except RequestLimit:
                        state['complete'] = True; state['budget_exhausted'] = True
                        save(state_path, state)
                        break
                    except ContainerOOM as exc:
                        generation = {'generator': group, 'seed': seed, 'status': 'RESOURCE_LIMIT',
                            'resource_reason': 'CONTAINER_OOM', 'source_dir': str(source / 'source'),
                            'source_files': [], 'generation_seconds': time.monotonic()-started,
                            'api_requests': 0, 'api_cost_cny': None}
                        save(source / 'generation.json', generation)
                        save(case / 'resource-error.json', {'reason': 'CONTAINER_OOM', 'error': str(exc), 'time': now()})
                    except InfrastructureError as exc:
                        save(case / 'infrastructure-error.json', {'error': str(exc), 'time': now()})
                        raise
                record = {'schema': 1, 'case_id': case_id, 'generator': group, 'repetition': rep,
                          'seed': seed, 'generation': generation, 'created': now()}
                save(record_path, record)
                state.update(next_index=index+1, seconds=state['seconds'] + generation['generation_seconds'])
                save(state_path, state)
                print(case_id, generation['status'], flush=True)
                index += 1
            # Same evaluation phase for every generated program; it never feeds back to generation.
            if args.generation_only:
                continue
            evaluate_records(run_dir, cfg, group_dir)
    marker = 'generation-completed.json' if args.generation_only else 'completed.json'
    save(run_dir / marker, {'time': now(), 'generation_only': args.generation_only})
    print('DONE:', run_dir, flush=True)
    return run_dir


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config')
    p.add_argument('--generators', nargs='+', choices=GROUPS, default=list(GROUPS))
    p.add_argument('--pilot', action='store_true')
    p.add_argument('--attempts', type=int)
    p.add_argument('--mode', choices=['attempts','time'], default='attempts')
    p.add_argument('--seconds', type=int, default=1800)
    p.add_argument('--max-requests', type=int, help='Explicit request-cap override, including transport retries')
    p.add_argument('--resume', help='Resume a run with the same code/config/image')
    p.add_argument('--generation-only', action='store_true')
    p.add_argument('--auto-evaluate', action='store_true', help='Generate the selected groups, then run the complete common evaluation and five-dimension measurements')
    args = p.parse_args()
    try:
        if args.auto_evaluate: args.generation_only = True
        directory = run(args)
        if args.auto_evaluate:
            from evaluate_generated import evaluate_runs
            evaluate_runs([directory])
    except (InfrastructureError, ValueError, RuntimeError) as exc:
        p.exit(1, type(exc).__name__ + ': ' + str(exc) + '\n')

if __name__ == '__main__':
    main()
