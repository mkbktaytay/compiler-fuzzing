from .common import digest
from .compiler import run_configuration
from .validator import syntax_check
from .sanitizer import ubsan_check

PAIRS = [('gcc_O0','gcc_O2'), ('gcc_O0','gcc_O3'), ('clang_O0','clang_O2'),
         ('clang_O0','clang_O3'), ('gcc_O0','clang_O0'), ('gcc_O2','clang_O2'), ('gcc_O3','clang_O3')]

def fingerprint(candidate):
    import json
    return digest(json.dumps({k: candidate.get(k) for k in ('type', 'stage', 'configurations', 'observation')}, sort_keys=True))

def compare_results(matrix, eligible):
    failures = []
    for left, right in PAIRS:
        a, b = matrix.get(left), matrix.get(right)
        if not a or not b or a['runtime_status'] != 'SUCCESS' or b['runtime_status'] != 'SUCCESS':
            continue
        if (a['run']['stdout'],a['run'].get('exit_code',0)) != (b['run']['stdout'],b['run'].get('exit_code',0)):
            failures.append({'type': 'MISMATCH', 'stage': 'differential',
                'comparison': 'intra' if left.split('_')[0] == right.split('_')[0] else 'cross',
                'configurations': [left, right], 'eligible': eligible,
                'observation': [digest(a['run']['stdout']+'\nexit='+str(a['run'].get('exit_code',0))), digest(b['run']['stdout']+'\nexit='+str(b['run'].get('exit_code',0)))]})
    return failures

def evaluate(cfg, generation, sandbox):
    syntax = syntax_check(cfg, generation, sandbox)
    sanitizer = ubsan_check(cfg, generation, sandbox, syntax)
    clean = all(r['status'] == 'SANITIZER_CLEAN' for r in sanitizer.values())
    valid_syntax = all(r['status'] == 'SUCCESS' for r in syntax.values())
    matrix, failures = {}, []
    for name, r in syntax.items():
        if r['status'] in ('COMPILER_CRASH', 'COMPILE_TIMEOUT'):
            failures.append({'type': r['status'], 'stage': 'syntax', 'configurations': [name],
                             'eligible': True, 'observation': r['status']})
    for compiler, spec in cfg['compilers'].items():
        for opt in spec['optimization']:
            key = compiler + '_' + opt
            if syntax[compiler]['status'] != 'SUCCESS':
                matrix[key] = {'compiler': compiler, 'optimization': opt, 'compile_status': 'NOT_RUN',
                               'runtime_status': 'NOT_RUN', 'compile': None, 'run': None}
                continue
            r = run_configuration(cfg, generation, sandbox, compiler, opt)
            matrix[key] = r
            if r['compile_status'] in ('COMPILER_CRASH', 'COMPILE_TIMEOUT'):
                failures.append({'type': r['compile_status'], 'stage': 'matrix', 'configurations': [key],
                                 'eligible': True, 'observation': r['compile_status']})
            if r['runtime_status'] in ('RUNTIME_CRASH', 'TIMEOUT', 'RUNTIME_ERROR'):
                failures.append({'type': 'RUNTIME_' + r['runtime_status'].removeprefix('RUNTIME_'),
                    'stage': 'execution', 'configurations': [key], 'eligible': clean,
                    'observation': r['run']['exit_code']})
    all_success = all(r['runtime_status'] == 'SUCCESS' for r in matrix.values())
    failures += compare_results(matrix, clean and all_success)
    observed_ub = any(r['status'] == 'UBSAN_REPORT' for r in sanitizer.values())
    for candidate in failures:
        candidate.update(signature=fingerprint(candidate), confirmed_bug=False,
                         status='CANDIDATE' if candidate['eligible'] else 'UB_SUSPECTED' if observed_ub else 'FILTERED')
    return {'syntax': syntax, 'sanitizer': sanitizer, 'matrix': matrix,
            'syntax_valid': valid_syntax, 'sanitizer_clean': clean,
            'valid': valid_syntax and clean and all_success,
            'failures': failures, 'semantics_proven': False}
