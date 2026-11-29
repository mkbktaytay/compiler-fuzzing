import re
from .compiler import command, compile_status, runtime_status
UB = re.compile(r'runtime error:|UndefinedBehaviorSanitizer|SUMMARY:.*undefined', re.I)

def ubsan_check(cfg, generation, sandbox, syntax):
    results = {}
    for compiler in cfg['compilers']:
        if syntax[compiler]['status'] != 'SUCCESS':
            results[compiler] = {'status': 'NOT_RUN', 'compile': None, 'run': None}
            continue
        target = '/work/ubsan-' + compiler
        argv = command(cfg, generation, sandbox, compiler,
            ['-O1', '-fsanitize=undefined', '-fno-sanitize-recover=all', '-g', '-o', target])
        cr = sandbox.run(argv, cfg['experiment']['compiler_timeout'])
        status = compile_status(cr)
        rr = None
        if status == 'SUCCESS':
            rr = sandbox.run([target], cfg['experiment']['execution_timeout'])
            status = 'UBSAN_REPORT' if UB.search(rr['stderr']) else runtime_status(rr,generation.get('observe_exit_status',False))
            if status == 'SUCCESS':
                status = 'SANITIZER_CLEAN'
        results[compiler] = {'status': status, 'compile': cr, 'run': rr}
    return results
