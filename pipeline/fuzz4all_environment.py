"""Probe the C23 interfaces requested by the original Fuzz4All documentation."""
from .sandbox import InfrastructureError

SOURCE='''#include <stdio.h>
#include <stdbit.h>
#include <stdckdint.h>
int main(void) {
    int sum=0;
    if (ckd_add(&sum,40,2)) return 1;
    printf("%d %u\\n",sum,stdc_count_ones(7u));
    return 0;
}
'''

def check(cfg,box):
    settings=cfg['generators'].get('fuzz4all',{})
    if not settings.get('c23_preflight'):return {'status':'NOT_REQUESTED'}
    put=box.run(['python3','-c','from pathlib import Path;import sys;Path("/work/c23-probe.c").write_text(sys.argv[1])',SOURCE],5)
    if put['exit_code'] or put['timeout']:raise InfrastructureError('Cannot write C23 environment probe')
    compilers={name:spec['path'] for name,spec in cfg['compilers'].items()}
    compilers['fuzz4all-target']=settings['target']
    results={}
    for name,compiler in compilers.items():
        cr=box.run([compiler,'-std=c2x','-pedantic-errors','/work/c23-probe.c','-o','/work/c23-probe'],20)
        if cr['exit_code'] or cr['timeout'] or cr['output_limited']:
            raise InfrastructureError('C23 preflight failed for '+name+': stdbit.h/stdckdint.h must compile; '
                                      'prepare compiler-fuzzing:c23-v2 before paid generation. '+cr['stderr'][:1000])
        rr=box.run(['/work/c23-probe'],5)
        if rr['exit_code'] or rr['timeout'] or rr['stdout']!='42 3\n':
            raise InfrastructureError('C23 environment probe execution failed for '+name)
        results[name]={'compile':cr,'run':rr}
    return {'status':'READY','compilers':results}
