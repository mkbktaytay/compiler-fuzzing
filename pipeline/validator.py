from .compiler import command, compile_status

def syntax_check(cfg, generation, sandbox):
    results = {}
    for compiler in cfg['compilers']:
        argv = command(cfg, generation, sandbox, compiler, ['-fsyntax-only'])
        r = sandbox.run(argv, cfg['experiment']['compiler_timeout'])
        results[compiler] = {'status': compile_status(r), 'process': r}
    return results
