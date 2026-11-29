#!/usr/bin/env python3
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.reducer import reduce_failure
p=argparse.ArgumentParser()
p.add_argument('--record', required=True)
p.add_argument('--candidate', type=int, default=0)
p.add_argument('--out', required=True)
a=p.parse_args()
r=reduce_failure(a.record,a.candidate,a.out)
print('Failure preserved:',r['failure_preserved'],'LOC:',r['original_loc'],'->',r['reduced_loc'])
