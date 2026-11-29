"""Original FeatureFuzz CoverageSampler and exact native GCC compilation in Docker."""
import base64,json,os,subprocess,sys,zlib
from pathlib import Path
sys.path.insert(0,'/tools/methods/FeatureFuzz')
from FeatureFuzz.strategies.feedback.coverage import CoverageSampler
s=json.loads(sys.argv[1]);sampler=CoverageSampler(s['total_sites'])
if s.get('coverage'):sampler.shm.write(zlib.decompress(base64.b64decode(s['coverage'])))
args=['/native/install/bin/g++','-O2','-std=c++20','-x','c++','-o','/dev/null','-']
env=dict(os.environ,__AFL_BB_SHM_ID=str(sampler.shm.id),FEATUREFUZZ_MISSED_LOG='/work/missing-sites.log')
try:
 p=subprocess.run(args,input=s['code'],capture_output=True,text=True,errors='replace',timeout=30,env=env)
 result={'exit_code':p.returncode,'stderr':p.stderr[:100000],'timeout':False}
except subprocess.TimeoutExpired as exc:result={'exit_code':None,'timeout':True,'stderr':str(exc.stderr or '')[:100000]}
missed=Path('/work/missing-sites.log')
if missed.exists():raise RuntimeError('Native GCC contains unmapped coverage PCs; refusing incomplete feedback')
current=sampler.sample();data=current.bits.tobytes()
result.update(coverage=base64.b64encode(zlib.compress(data)).decode(),covered_sites=int(current.get_covered_branches_count()),
              total_sites=s['total_sites'],native_compile_flags=args[1:])
print(json.dumps(result))
