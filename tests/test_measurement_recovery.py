from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from resume_saved_measurements import SAFE_INVOKE,isolated_worker

def test_measurement_timeout_kills_process_group_and_waits(tmp_path):
    events=[]
    class Process:
        pid=123
        returncode=-9
        def wait(self,timeout=None):
            events.append(('wait',timeout))
            if timeout is not None:raise subprocess.TimeoutExpired('fixture',timeout)
    def popen(argv,**kwargs):
        assert kwargs['start_new_session'] is True
        events.append(('popen',argv));return Process()
    scope={'Path':Path,'subprocess':SimpleNamespace(Popen=popen,TimeoutExpired=subprocess.TimeoutExpired),
           'os':SimpleNamespace(killpg=lambda pid,sig:events.append(('killpg',pid)))}
    exec(SAFE_INVOKE,scope)
    result=scope['invoke'](['fixture'],1,tmp_path)
    assert result['status']=='TIMEOUT' and result['exit_code'] is None
    assert events==[('popen',['fixture']),('wait',1),('killpg',123),('wait',None)]

def test_recovery_worker_preserves_measurement_logic():
    from pipeline.common import ROOT
    worker=isolated_worker()
    original=(ROOT/'pipeline/metrics_worker.py').read_text()
    assert worker[worker.index('def measure('):]==original[original.index('def measure('):]
    compile(worker,'recovery_worker','exec')

def test_generation_failure_needs_no_oracle_or_profile(tmp_path):
    from pipeline.common import save,inventory
    from recover_coverage_export import inspect_group
    source=tmp_path/'source';source.mkdir()
    save(tmp_path/'csmith/rep-0/case/record.json',{'case_id':'case','generation':{
        'status':'GENERATION_ERROR','source_files':[],'source_dir':str(source),
        'file_hashes':inventory(source),'source_hash':'fixture'}})
    save(tmp_path/'metrics/csmith/rep-0/case.json',{'case_id':'case','status':'NO_GENERATED_INPUT',
        'source_hash':'fixture','original_valid':False,'identity':'fixture','coverage_jobs':[]})
    m={'mode':'attempts','attempts':1,'config':{'measurement':{'optimizations':['O2','O3'],'coverage':{'enabled':True}}}}
    _,profile,_,_,jobs,_=inspect_group(tmp_path,m,'csmith',0)
    assert not jobs and not profile.exists()
