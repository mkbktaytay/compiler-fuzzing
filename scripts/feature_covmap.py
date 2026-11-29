#!/usr/bin/env python3
"""Assign collision-free global IDs to actual final-ELF sanitizer coverage sites."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess


def addresses(path):
 process=subprocess.Popen(['objdump','-d','--no-show-raw-insn',str(path)],stdout=subprocess.PIPE,text=True)
 pending=False;found=[]
 for line in process.stdout:
  match=re.match(r'^\s*([0-9a-f]+):\s+(.*)',line)
  if not match:continue
  address=int(match[1],16);instruction=match[2]
  if pending:found.append(address);pending=False
  if re.search(r'\bcallq?\b.*<__sanitizer_cov_trace_pc>',instruction):pending=True
 if process.wait()!=0:raise RuntimeError('objdump failed for '+str(path))
 return sorted(set(found))

def create(paths):
 result=[];offset=0
 for path in paths:
  path=Path(path);pcs=addresses(path)
  if not pcs:continue
  output=Path(str(path)+'.covmap')
  with output.open('wb') as f:
   f.write(struct.pack('<Q',len(pcs)))
   for i,pc in enumerate(pcs):f.write(struct.pack('<QI',pc,offset+i))
  result.append({'binary':str(path),'sites':len(pcs),'first_id':offset,
                 'map_sha256':hashlib.sha256(output.read_bytes()).hexdigest()})
  offset+=len(pcs)
 if not offset:raise RuntimeError('No genuine coverage calls in selected binaries')
 return {'total_sites':offset,'binaries':result,'identity':'collision-free native basic-block coverage PCs; exact __AFL_BB_SHM_ID bit ABI'}

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('binaries',nargs='+');p.add_argument('--out',required=True);a=p.parse_args()
 Path(a.out).write_text(json.dumps(create(a.binaries),indent=2)+'\n')
