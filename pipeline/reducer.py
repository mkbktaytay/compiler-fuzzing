import json
import shlex
import shutil
import time
from pathlib import Path
from .common import ROOT, load, save, inventory
from .sandbox import Sandbox
from .differential import evaluate
from .reproducer import reproduce

def reduce_failure(record_path, candidate_index, destination):
    record = load(record_path)
    failure = record['evaluation']['failures'][candidate_index]
    if not failure.get('reproducible') or not failure['eligible']:
        raise ValueError('Reduction requires an eligible reproducible candidate')
    run = next(p for p in Path(record_path).resolve().parents if (p / 'manifest.json').exists())
    manifest = load(run / 'manifest.json')
    cfg = manifest['config']
    generation = record['generation']
    source = Path(generation['source_dir'])
    if inventory(source) != generation['file_hashes']:
        raise ValueError('Original source changed')
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    spec = {'config': cfg, 'generation': generation, 'failure': failure}
    with Sandbox(cfg, source) as box:
        image = box._call(['docker', 'inspect', '--format', '{{.Image}}', box.name]).strip()
        if image != manifest['image_id']:
            raise ValueError('Compiler image changed; restore the recorded image')
        box.run(['cp', '-R', '/src', '/work/reduce'], 10)
        box.run(['chmod', '-R', 'u+w', '/work/reduce'], 10)
        # Write oracle inputs without exposing a host writable mount.
        box.run(['python3', '-c', 'from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])',
                 '/work/reduction-spec.json', json.dumps(spec)], 10)
        oracle = '#!/bin/sh\nexport COMPILER_STUDY_ORACLE=1\nexec python3 /opt/framework/scripts/interesting.py\n'
        box.run(['python3', '-c', 'from pathlib import Path; import sys; p=Path(sys.argv[1]); p.write_text(sys.argv[2]); p.chmod(0o755)',
                 '/work/reduce/interestingness.sh', oracle], 10)
        first = box.run(['./interestingness.sh'], 300, cwd='/work/reduce')
        if first['exit_code'] != 0:
            raise ValueError('Original failure predicate not preserved by reduction preflight')
        argv = ['creduce', '--n', str(cfg['reduction']['workers']), './interestingness.sh', *generation['source_files']]
        result = box.run(argv, cfg['reduction']['timeout'], cwd='/work/reduce')
        box.copy_out('/work/reduce', destination / 'reduced')
    reduced = dict(generation, source_dir=str(destination / 'reduced'), file_hashes=inventory(destination / 'reduced'))
    with Sandbox(cfg, destination / 'reduced') as box:
        final = evaluate(cfg, reduced, box)
        final = reproduce(cfg, reduced, final, destination, box)
    preserved = any(f['signature'] == failure['signature'] and f.get('reproducible') for f in final['failures'])
    loc = lambda p: sum(len((p / f).read_text().splitlines()) for f in generation['source_files'])
    before, after = loc(source), loc(destination / 'reduced')
    summary = {'original_record': str(Path(record_path).resolve()), 'failure': failure,
        'reducer_success': result['exit_code'] == 0, 'reducer_timeout': result['timeout'],
        'command': argv, 'process': result, 'seconds': time.monotonic()-started,
        'original_loc': before, 'reduced_loc': after, 'reduction_ratio': 1-after/before if before else None,
        'failure_preserved': preserved, 'post_validation': final, 'confirmed_bug': False}
    save(destination / 'reduction.json', summary)
    return summary
