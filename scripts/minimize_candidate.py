#!/usr/bin/env python3
"""Independent hand reductions; original source/records remain unchanged."""
import copy,importlib.util,json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,load,save
from pipeline.sandbox import Sandbox
out=ROOT/'investigations/deepseek-00841'; variants=out/'variants';variants.mkdir(exist_ok=True)
original=(out/'source/test.c').read_text()
minimal=original
start=minimal.index('        for (uint32_t i = 0; i < 64; ++i) {\n            uint32_t v')
end=minimal.index('\n    }\n\n    uint32_t final32',start)
minimal=minimal[:start]+minimal[end:]
minimal=re.sub(r'    uint64_t acc = .*?;\n','',minimal)
minimal=minimal.replace('    uint64_t final64 = 0;\n','')
minimal=re.sub(r'        final64 \+= .*?;\n','',minimal)
minimal=re.sub(r'    printf\([\s\S]*?\);','    printf("%" PRIu32 "\\\\n", final32);',minimal)
(variants/'drop-acc64.c').write_text(minimal)
spec=importlib.util.spec_from_file_location('reference',ROOT/'scripts/reference_candidate.py');reference=importlib.util.module_from_spec(spec);spec.loader.exec_module(reference)
mix=original[original.index('static uint32_t mix32'):original.index('static uint64_t mix64')]
head='#include <stdint.h>\n#include <inttypes.h>\n#include <stdio.h>\n'+mix
arrays='\n'.join('static uint32_t '+n+'[64]={'+','.join(str(x)+'u' for x in getattr(reference,n))+'};' for n in ('a','b','c'))
loop='uint32_t final32=0;for(uint32_t i=0;i<64;i++) final32 ^= mix32(a[i]+c[i]+b[(i*7u)&63u]);printf("%" PRIu32 "\\n", final32);'
(variants/'fixed-arrays.c').write_text(head+arrays+'\nint main(void){'+loop+'return 0;}\n')
results={};cfg=load(out/'original-manifest.json')['config']
for variant in sorted(variants.glob('*.c')):
 source=variants/variant.stem;source.mkdir(exist_ok=True);(source/'test.c').write_text(variant.read_text())
 with Sandbox(cfg,source) as box:
  items={}
  for cc,opt,flags in [('gcc','O2',[]),('clang','O0',[]),('clang','O2',[]),('clang','O3',[]),('clang','O2',['-fno-vectorize']),('clang','O2',['-fsanitize=address,undefined','-fno-sanitize-recover=all'])]:
   key=cc+'-'+opt+' '+' '.join(flags)
   cr=box.run(['/usr/bin/'+cc,'-std=c11','-'+opt,*flags,'/src/test.c','-o','/work/check'],30)
   rr=box.run(['/work/check'],10) if cr['exit_code']==0 else None
   items[key]={'compile':cr,'run':rr};print(variant.name,key,rr['stdout'].strip() if rr else cr['stderr'],flush=True)
  results[variant.name]=items
 save(out/'manual-reduction.json',results)
