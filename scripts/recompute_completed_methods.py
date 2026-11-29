#!/usr/bin/env python3
"""Serial, durable recovery queue for completed generation runs; never calls APIs."""
import argparse
import csv
import fcntl
import importlib
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save,now
from recover_coverage_export import recover
from resume_saved_measurements import resume

def export_summary(plan,output):
    rows=[]
    for item in plan['runs']:
        if item['status']!='COMPLETE':continue
        run=Path(item['run']);m=load(run/'manifest.json')
        for row in load(run/'analysis/summary.json'):
            rows.append({**row,'run':str(run),'study':m['study'],'oracle_image_id':m['image_id']})
    save(output/'summary.json',rows)
    if rows:
        columns=list(dict.fromkeys(key for row in rows for key in row))
        with (output/'summary.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=columns);writer.writeheader();writer.writerows(rows)
    save(output/'comparison-notes.json',{'note':'Rows retain their original study and oracle image. Different images/studies are not a controlled same-environment comparison.','updated':now()})

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--plan',type=Path,required=True);a=p.parse_args()
    output=a.plan.resolve().parent
    with (output/'queue.lock').open('a') as queue_lock:
        fcntl.flock(queue_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plan=load(a.plan)
        plan.update(status='RUNNING',updated=now());save(a.plan,plan)
        while any(row['status'] not in ('COMPLETE','FAILED') for row in plan['runs']):
            progressed=False
            for item in plan['runs']:
                if item['status'] in ('COMPLETE','FAILED'):continue
                run=Path(item['run'])
                with (run/'run.lock').open('a') as lock:
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        item.update(status='WAITING_FOR_ORIGINAL_RUN',updated=now());save(a.plan,plan)
                        continue
                    progressed=True
                    item.update(status='RUNNING',started=now());plan.update(active_run=str(run),updated=now());save(a.plan,plan)
                    print('START',item['method'],run,flush=True)
                    try:
                        # Long queues pick up reviewed recovery fixes at a run boundary.
                        recovery_module=importlib.reload(importlib.import_module('recover_coverage_export'))
                        resume_module=importlib.reload(importlib.import_module('resume_saved_measurements'))
                        m=load(run/'manifest.json')
                        complete=all((run/'metrics'/g/f'rep-{rep}'/(r['case_id']+'.json')).exists()
                            for g in m['groups'] for rep in range(m['repetitions'])
                            for r in (load(path) for path in (run/g/f'rep-{rep}').glob('*/record.json')))
                        if complete:recovery_module.recover(run)
                        else:resume_module.resume(run)
                        item.update(status='COMPLETE',finished=now())
                        print('COMPLETE',item['method'],flush=True)
                    except Exception as exc:
                        item.update(status='FAILED',error_type=type(exc).__name__,error=str(exc),finished=now())
                        import traceback
                        traceback.print_exc()
                        print('FAILED',item['method'],flush=True)
                    plan.update(active_run=None,updated=now());save(a.plan,plan);export_summary(plan,output)
            if not progressed:
                print('WAITING: original commands hold remaining run locks; checking again in 30s',flush=True)
                time.sleep(30)
        plan.update(status='COMPLETE' if all(row['status']=='COMPLETE' for row in plan['runs']) else 'FINISHED_WITH_ERRORS',finished=now())
        save(a.plan,plan);export_summary(plan,output)

if __name__=='__main__':main()
