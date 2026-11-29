#!/usr/bin/env python3
"""Independent integer-only model of frozen llm-r0-00841 C program."""
import json
from pathlib import Path
U32=(1<<32)-1;U64=(1<<64)-1
def mix32(x):
 x=(x^(x>>16))*0x7feb352d&U32;x=(x^(x>>15))*0x846ca68b&U32
 return x^(x>>16)
def mix64(x):
 x=(x^(x>>30))*0xbf58476d1ce4e5b9&U64;x=(x^(x>>27))*0x94d049bb133111eb&U64
 return x^(x>>31)
a=[mix32((i+0x9e3779b9)&U32) for i in range(64)]
b=[mix32(x^0x85ebca6b) for x in a];c=[0]*64;acc=0x123456789abcdef0
for round in range(8):
 r=mix32(round+0x27d4eb2f);s=mix32(r^0x165667b1)
 for i in range(64):
  x=a[i];y=b[(i+round)&63];z=x^y;w=((x+y)&U32)^((x-y)&U32)
  t=((z<<7)|(z>>25))&U32;u=((w<<13)|(w>>19))&U32
  c[i]=mix32(((t+r+i) if i%2==0 else (u+s+i))&U32)
  kind=c[i]&3
  if kind==0:c[i]^=0xa5a5a5a5
  elif kind==1:c[i]=(c[i]+0x3c6ef372)&U32
  elif kind==2:c[i]=(c[i]-0x9e3779b9)&U32
  else:c[i]=((c[i]<<5)|(c[i]>>27))&U32
  a[i]=mix32(c[i]^a[(i+1)&63]);b[i]=mix32((a[i]+b[(i+3)&63]+round)&U32)
 for i in range(64):
  v=c[i];q=v^(v>>11);p=(q+((q<<3)&U32))&U32;m=p^(p>>5)
  if m&7<4:acc=(acc+m*(i+1))&U64
  else:acc^=mix64(m+i)
  acc=((acc<<7)|(acc>>57))&U64;acc=(acc+0x9e3779b97f4a7c15)&U64
f32=f64=0
for i in range(64):
 f32^=mix32((a[i]+c[i]+b[(i*7)&63])&U32)
 f64=(f64+mix64(a[i]^(b[i]<<32)^c[i]))&U64
result=f'{f32} {f64} {acc}\n'
print(result,end='')
if __name__=='__main__':
 dest=Path(__file__).resolve().parents[1]/'investigations/deepseek-00841/reference.json'
 dest.write_text(json.dumps({'method':'independent Python fixed-width unsigned arithmetic translation','stdout':result,'limitation':'manual translation is supporting evidence, not formal proof'},indent=2)+'\n')
