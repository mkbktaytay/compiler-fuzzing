#!/usr/bin/env python3
"""Evaluate completed generation runs without importing credentials or calling any API."""
import argparse
import fcntl
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT, load, save, now
from run_experiment import environment, source_identity, evaluate_records
from analyze_results import analyze


def select_latest(root=ROOT, groups=None, study=None):
    groups = groups or ('csmith','yarpgen','fuzz4all','whitefox','featurefuzz','legofuzz')
    expected = study or load_settings(root)
    selected = {}
    for path in sorted((root / 'results/runs').glob('*/manifest.json')):
        m = load(path)
        if (m.get('workflow') != 'generation-only' or m.get('pilot') or m.get('fixture_only')
                or m.get('study') != expected or not (path.parent / 'generation-completed.json').exists()):
            continue
        for group in m['groups']:
            selected[group] = path.parent
    missing = set(groups) - selected.keys()
    if missing:
        raise ValueError('Generate the selected groups first; missing: ' + ', '.join(sorted(missing)))
    return list(dict.fromkeys(selected[g] for g in groups))


def load_settings(root):
    import yaml
    return yaml.safe_load((root / 'config/experiment.yaml').read_text())['experiment']['name']


def evaluation_identity(m):
    # Generation adapters, prompts and API prices differ; the evaluation must not.
    cfg = m['config']
    fields = {k: cfg['experiment'][k] for k in
              ('language', 'compiler_timeout', 'execution_timeout', 'reproducibility_runs')}
    return {'image_id': m['image_id'], 'compilers': cfg['compilers'],
            'sandbox': cfg['sandbox'], 'limits': fields,
            'measurement': cfg.get('measurement'), 'measurement_environment': m.get('measurement_environment')}


def evaluate_runs(runs, export=True):
    runs = [Path(p).resolve() for p in runs]
    if not runs:
        raise ValueError('No generation runs selected')
    manifests = [load(p / 'manifest.json') for p in runs]
    # Preflight every selected run before modifying any records.
    identity = evaluation_identity(manifests[0])
    for run, m in zip(runs, manifests):
        if not (run / 'generation-completed.json').exists():
            raise ValueError('Generation not complete: ' + str(run))
        if evaluation_identity(m) != identity:
            raise ValueError('Selected runs have different evaluation environments or limits')
        if m['source_identity'] != source_identity():
            raise ValueError('Framework changed since generation: ' + str(run))
        current = environment(m['config'])
        if current['image_id'] != m['image_id']:
            raise ValueError('Recorded compiler image unavailable: ' + str(run))
        for group in m['groups']:
            for rep in range(m['repetitions']):
                directory = run / group / f'rep-{rep}'
                state = load(directory / 'generation-state.json')
                if not state.get('complete') or state.get('budget_exhausted'):
                    raise ValueError('Generation budget incomplete: ' + str(directory))
                records = list(directory.glob('*/record.json'))
                if m['mode'] == 'attempts' and len(records) != m['attempts']:
                    raise ValueError('Generation count mismatch: ' + str(directory))
    for run, m in zip(runs, manifests):
        with (run / 'run.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print('EVALUATING:', run, flush=True)
            for group in m['groups']:
                for rep in range(m['repetitions']):
                    evaluate_records(run, m['config'], run / group / f'rep-{rep}')
            if export and m['config'].get('measurement', {}).get('enabled'):
                from pipeline.measurement import measure_run
                measure_run(run)
            save(run / 'completed.json', {'time': now(), 'generation_only': False,
                                         'evaluation_mode': 'separate-unified-evaluation'})
        if export:
            analyze(run)
    if export:
        import pandas as pd
        from datetime import datetime
        dest = ROOT / 'results/comparisons' / datetime.now().strftime('%Y%m%dT%H%M%S')
        dest.mkdir(parents=True, exist_ok=False)
        # Each completed method contributes only its latest compatible run.
        selected = {}
        study = manifests[0].get('study')
        if not any(m.get('fixture_only') or m.get('pilot') for m in manifests):
            for path in sorted((ROOT/'results/runs').glob('*/manifest.json')):
                candidate=load(path)
                if candidate.get('fixture_only') or candidate.get('pilot') or candidate.get('study')!=study:continue
                if not (path.parent/'completed.json').exists():continue
                if evaluation_identity(candidate)!=identity:continue
                for group in candidate['groups']:selected[group]=path.parent
        for run,m in zip(runs,manifests):
            for group in m['groups']:selected[group]=run
        for name in ('generation','execution','failures','summary','reductions','quality','diversity','exploration','bug_finding','efficiency','pass_activity','memory_access','case_structure'):
            rows=[]
            for group,run in selected.items():
                path=run/'analysis'/(name+'.json')
                if path.exists():rows.extend(item for item in load(path) if item.get('generator',group)==group)
            save(dest/(name+'.json'),rows)
            pd.DataFrame(rows).to_csv(dest/(name+'.csv'),index=False)
        from pipeline.evaluation_metrics import compare_coverage, size_matched
        compare_coverage(selected,dest);size_matched(selected,dest)
        save(dest/'manifest.json', {'runs':list(dict.fromkeys(str(p) for p in selected.values())),
             'selected_methods':{g:str(p) for g,p in selected.items()},'evaluation_identity':identity,
             'fixture_only':any(m.get('fixture_only',False) for m in manifests)})
        print('COMPARISON:', dest, flush=True)
    return runs


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runs', nargs='+', type=Path, help='Explicit generation run directories')
    p.add_argument('--generators', nargs='+', choices=['csmith','yarpgen','fuzz4all','whitefox','featurefuzz','legofuzz'], help='Groups selected when --runs is omitted')
    p.add_argument('--study', help='Study name for latest-run selection')
    args = p.parse_args()
    try:
        evaluate_runs(args.runs if args.runs else select_latest(groups=args.generators, study=args.study))
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        p.exit(1, str(exc) + '\n')
