import time
from pathlib import Path
from pipeline.common import digest, inventory, save

def finish(directory, tool, seed, started, metadata):
    directory = Path(directory)
    source = directory / 'source'
    files = sorted(p.name for p in source.iterdir() if p.is_file() and p.suffix in ('.c','.cc','.cpp','.cxx'))
    hashes = inventory(source)
    result = {'generator': tool, 'seed': seed, 'source_files': files,
              'source_dir': str(source.resolve()), 'file_hashes': hashes,
              'source_bytes': sum((source / f).stat().st_size for f in files),
              'source_loc': sum(len((source / f).read_text(errors='replace').splitlines()) for f in files),
              'source_hash': digest(__import__('json').dumps(hashes, sort_keys=True)),
              'generation_seconds': time.monotonic() - started, **metadata}
    save(directory / 'generation.json', result)
    return result

def traditional(cfg, tool, seed, directory, sandbox_class=None):
    from pipeline.sandbox import Sandbox
    sandbox_class = sandbox_class or Sandbox
    directory = Path(directory)
    (directory / 'source').mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    spec = cfg['generators'][tool]
    with sandbox_class(cfg) as box:
        command = [spec['executable'], *spec['args']]
        command += ['--seed', str(seed)] if tool == 'csmith' else ['-s', str(seed)]
        r = box.run(command, cfg['experiment']['generation_timeout'])
        if tool == 'csmith':
            (directory / 'source/test.c').write_text(r['stdout'])
            copied = box.run(['cp', '-R', spec['runtime'], '/work/runtime'], 30)
            if copied['exit_code'] or copied['timeout']:
                from pipeline.sandbox import InfrastructureError
                raise InfrastructureError('Csmith runtime copy failed: ' + copied['stderr'])
            box.copy_out('/work/runtime', directory / 'source/runtime')
        else:
            box.copy_out('/work', directory / 'source')
    success = r['exit_code'] == 0 and not r['timeout'] and not r['output_limited']
    return finish(directory, tool, seed, started,
                  {'status': 'GENERATED' if success else 'GENERATION_ERROR',
                   'process': r, 'api_requests': 0,
                   'api_cost_cny': None, 'cost_applicability': 'not_applicable',
                   'semantic_note': 'YARPGen v1 may use implementation-defined behavior; UBSan is a screen, not a proof.'})
