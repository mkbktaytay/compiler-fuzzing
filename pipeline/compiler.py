import re
from pathlib import Path

ICE = re.compile(r'internal compiler error|PLEASE submit a bug report|LLVM ERROR|clang frontend command failed|Stack dump:', re.I)

def compile_status(result):
    if result['timeout']:
        return 'COMPILE_TIMEOUT'
    if result['output_limited']:
        return 'OUTPUT_LIMIT'
    if result.get('resource_limited') or result['exit_code'] in (-9, 137) or 'Killed signal terminated program' in result['stderr']:
        return 'RESOURCE_LIMIT'
    if result['exit_code'] < 0 or ICE.search(result['stderr']):
        return 'COMPILER_CRASH'
    return 'SUCCESS' if result['exit_code'] == 0 else 'COMPILE_ERROR'

def runtime_status(result, observe_exit_status=False):
    if result['timeout']:
        return 'TIMEOUT'
    if result['output_limited']:
        return 'OUTPUT_LIMIT'
    if result.get('resource_limited') or result['exit_code'] in (-9, 137) or 'Killed signal terminated program' in result['stderr']:
        return 'RESOURCE_LIMIT'
    if observe_exit_status and 0 <= result['exit_code'] <= 255:
        return 'SUCCESS'
    if result['exit_code'] < 0 or result['exit_code'] in (132, 134, 135, 136, 137, 139):
        return 'RUNTIME_CRASH'
    return 'SUCCESS' if result['exit_code'] == 0 else 'RUNTIME_ERROR'

def command(cfg, generation, sandbox, compiler, extra):
    src = sandbox.source_path
    language=generation.get('language',cfg['experiment']['language'])
    executable=cfg['compilers'][compiler]['path']
    if language.startswith(('c++','gnu++')):
        executable=cfg['compilers'][compiler].get('cxx_path', '/usr/bin/g++' if compiler=='gcc' else '/usr/bin/clang++')
    return [executable, '-std=' + language,
            '-pedantic-errors', '-w', '-Wno-strict-prototypes', '-Wno-deprecated-non-prototype', '-I' + src, '-I' + src + '/runtime',
            *extra, *[src + '/' + f for f in generation['source_files']]]

def run_configuration(cfg, generation, sandbox, compiler, optimization):
    name = compiler + '_' + optimization
    executable = '/work/' + name
    argv = command(cfg, generation, sandbox, compiler, ['-' + optimization, '-o', executable])
    compiled = sandbox.run(argv, cfg['experiment']['compiler_timeout'])
    status = compile_status(compiled)
    result = {'compiler': compiler, 'optimization': optimization, 'compile_status': status,
              'compile': compiled, 'runtime_status': 'NOT_RUN', 'run': None}
    if status == 'SUCCESS':
        executed = sandbox.run([executable], cfg['experiment']['execution_timeout'])
        result.update(run=executed, runtime_status=runtime_status(executed,generation.get('observe_exit_status',False)))
    return result
