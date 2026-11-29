from .common import save
from .differential import evaluate
from .sandbox import InfrastructureError, ContainerOOM

def reproduce(cfg, generation, initial, directory, sandbox):
    candidates = initial['failures']
    if not candidates:
        return initial
    if not any(f['eligible'] for f in candidates):
        for f in candidates:
            f.update(reproducible=False, reproducibility_runs=[])
        return initial
    observations = []
    for trial in range(cfg['experiment']['reproducibility_runs']):
        try:
            result = evaluate(cfg, generation, sandbox)
        except ContainerOOM:
            raise
        except InfrastructureError as exc:
            result = {'infrastructure_error': str(exc), 'failures': []}
        save(directory / f'reproduction-{trial}.json', result)
        observations.append(result)
    for candidate in candidates:
        stable = [any(f['signature'] == candidate['signature'] and f['eligible'] for f in trial['failures'])
                  for trial in observations]
        infra = any('infrastructure_error' in o for o in observations)
        candidate.update(reproducibility_runs=stable,
            reproducible=candidate['eligible'] and all(stable) and not infra)
        if candidate['reproducible']:
            candidate['status'] = 'REPRODUCIBLE'
        elif candidate['eligible']:
            candidate['status'] = 'UNRESOLVED'
    return initial
