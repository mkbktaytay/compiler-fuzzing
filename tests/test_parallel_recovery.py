import concurrent.futures
from pathlib import Path
import sys
import threading
import time
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pipeline.common import save,digest
from pipeline.measurement_resources import ResourceSlots
from resume_measurements_parallel import merge_inputs,load_worker_states


def test_shared_worker_limit_and_exclusive_export(tmp_path):
    pool=ResourceSlots(tmp_path,memory_floor=0);stop=threading.Event()
    active=peak=0;lock=threading.Lock();exported=[]
    def work():
        nonlocal active,peak
        with pool.lease(stop):
            with lock:active+=1;peak=max(peak,active)
            time.sleep(.03)
            with lock:active-=1
    def export():
        with pool.lease(stop,export=True):
            assert active==0
            exported.append(True)
            time.sleep(.02)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        futures=[executor.submit(work) for _ in range(6)]+[executor.submit(export)]
        for f in futures:f.result(timeout=10)
    assert peak<=3 and peak>=2 and exported==[True]


def test_merge_includes_baseline_and_each_shard_exactly_once():
    baseline={'baseline_profile':'baseline.profdata'}
    workers={0:{'profile':'worker0.profdata'},1:{'profile':'worker1.profdata'},2:{'profile':None}}
    assert merge_inputs(baseline,workers)==['baseline.profdata','worker0.profdata','worker1.profdata']
    with pytest.raises(ValueError,match='more than once'):
        merge_inputs(baseline,{0:{'profile':'baseline.profdata'}})


def test_uncommitted_metric_is_replayed_and_duplicate_commits_rejected(tmp_path):
    dest=tmp_path/'metrics';dest.mkdir()
    records={case:{'generation':{'source_hash':case},'evaluation':{'valid':True}} for case in ('a','b')}
    for case in records:
        save(dest/(case+'.json'),{'identity':'fixture','source_hash':case,'status':'MEASURED','original_valid':True})
    committed=digest((dest/'a.json').read_bytes())
    state={'identity':'fixture','completed_cases':['a'],'row_sha256':{'a':committed},'profile':None}
    save(tmp_path/'worker-0/state.json',state)
    states,done=load_worker_states(tmp_path,records,dest,'fixture',[])
    assert done=={'a'} and 'b' not in done, 'A row without its atomic checkpoint pointer must be replayed'
    save(tmp_path/'worker-1/state.json',state)
    with pytest.raises(ValueError,match='Duplicate committed candidate'):
        load_worker_states(tmp_path,records,dest,'fixture',[])
