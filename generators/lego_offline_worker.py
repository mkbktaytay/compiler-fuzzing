"""Run the exact upstream extractor, I/O verifier, profiler, name deduplicator in sandbox."""
import json
import os
from pathlib import Path
import random
import runpy
import shutil
import sys
import time

spec=json.loads(sys.argv[1]);random.seed(spec['seed'])
root=Path('/work/upstream');output=Path('/work/artifacts');output.mkdir(parents=True,exist_ok=True)
if not root.exists():
    root.mkdir()
    shutil.copytree('/tools/methods/LegoFuzz/dbconstructor',root/'dbconstructor')
    for component,binary in [('functionextractor','functionextractor'),('profiler','profiler')]:
        link=root/'dbconstructor'/component/'build/bin';link.mkdir(parents=True,exist_ok=True)
        (link/binary).symlink_to('/lego-native/build18/'+component+'/bin/'+binary)
# Upstream Python assumes this import path for functioner, variable and profiler helpers.
sys.path[:0]=[str(root),str(root/'dbconstructor'),str(root/'dbconstructor/iogenerator')]
os.chdir(root/'dbconstructor');os.environ['CSMITH_HOME']='/tools/install/csmith'
mode=spec['stage'];count=spec['workers']
if mode=='extract':
    script=root/'dbconstructor/functionextractor/extract.py'
    argv=['--src','/src/generated','--dst',str(output/'extracted.jsonl'),'--cpu',str(count)]
elif mode=='io':
    script=root/'dbconstructor/iogenerator/generate.py'
    argv=['--src',str(output/'extracted.jsonl'),'--dst',str(output/'with-io.jsonl'),'--num',str(spec['io_pairs']),'--cpu',str(count)]
elif mode=='profile':
    script=root/'dbconstructor/profiler/profile.py'
    argv=['--src',str(output/'with-io.jsonl'),'--dst',str(output/'profiled.jsonl'),'--cpu',str(count)]
elif mode=='dedup':
    script=root/'dbconstructor/profiler/dedup.py'
    shutil.copyfile(output/'profiled.jsonl',output/'functions.jsonl')
    argv=[str(output/'functions.jsonl')]
else:raise ValueError('Unknown native stage')
sys.argv=[str(script),*argv]
runpy.run_path(str(script),run_name='__main__')
