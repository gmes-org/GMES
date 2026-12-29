"""Isolated local only. No model API credentials. Scores are not part of storage."""
import sys,json,subprocess,hashlib,os,tempfile,concurrent.futures as cf,shutil
from pathlib import Path
from atmem import Memory
from importlib.metadata import version
ROOT=Path.cwd()
assert version('atmem')=='2.9.3'
BINARY=ROOT/'tools/ledge/m'
assert hashlib.sha256((ROOT/'tools/momentum.tar.gz').read_bytes()).hexdigest()=='24349b1b5c4297c777bc8db1ec205d91928c4a6be7785ba2d28ff71bd7602322'
PROJECT=ROOT/'stores'/'study'
PROJECT.mkdir(exist_ok=True,parents=True)
def sha(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True).encode()).hexdigest()[:22]
def ledge(home,*args):
 proc=subprocess.run([BINARY,'mem',*args,'--json'],cwd=PROJECT,env={'HOME':str(home),'PATH':'/usr/bin:/bin'},capture_output=True,timeout=30)
 if proc.returncode: raise ValueError((proc.returncode,proc.stderr.decode()[:200]))
 return json.loads(proc.stdout)
def add(home,engine,turns,offset=0):
 if engine=='atmem':
  db=Memory(str(home/'data.db'),auto_vectors=False)
  try:
   for i,text in enumerate(turns,offset+1):
    res=db.add(text,user_id='pilot',infer=False,metadata={'turn':i,'session_id':'chat' if not offset else 'followup'})
    if not res['results']:raise ValueError(('skipped',i,res.get('skipped')))
  finally:db.close()
 else:
  for i,text in enumerate(turns,offset+1):
   ans=ledge(home,'remember',text,'--source-id',f't{i}')
   if not ans['saved']:raise ValueError('not written')
def retrieve(home,engine,turns,query):
 found=[]
 if engine=='ledge':
  reply=ledge(home,'recall',query,'--mode','auto','--max-bytes','4096')
  assert reply['engine']=='l3.5'
  for hit in reply['hits']:
   i=int(hit['source_id'][1:])
   assert hit['text']==turns[i-1]
   found.append(i)
 else:
  db=Memory(str(home/'data.db'),auto_vectors=False)
  try:
   for hit in db.search(query,user_id='pilot',limit=10)['results']:
    i=int(hit['metadata']['turn'])
    assert hit['memory']==turns[i-1]
    found.append(i)
  finally:db.close()
 ranked=list(dict.fromkeys(found))
 return {'ranked':ranked,'top':sorted(ranked[:4]),'packet':'\n'.join(f'{i}. {turns[i-1]}' for i in sorted(ranked[:4])) or '(empty)'}
def initialize(item):
 engine,turns=item
 home=ROOT/'stores'/engine/sha(turns)
 if (home/'complete').is_file():return
 home.parent.mkdir(exist_ok=True,parents=True)
 if home.exists():raise RuntimeError('unfinished store')
 with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
  scratch=Path(tmp)/'home'
  scratch.mkdir()
  add(scratch,engine,turns)
  (scratch/'complete').write_text('ok')
  scratch.rename(home)
def read(q):
 engine=q['engine'];turns=q['turns']
 h=ROOT/'stores'/engine/sha(turns)
 assert (h/'complete').exists()
 with tempfile.TemporaryDirectory(dir=ROOT/'stores') as tmp:
  home=Path(tmp)/'home'
  shutil.copytree(h,home)
  if q.get('save'):
   add(home,engine,[q['save']],len(turns))
   turns=turns+[q['save']]
  return retrieve(home,engine,turns,q['query'])
def batch(src):
 jobs=json.load(open(src))
 bases={(q['engine'],sha(q['turns'])):(q['engine'],q['turns']) for q in jobs}
 cache_dir=ROOT/'packets';cache_dir.mkdir(exist_ok=True)
 def get(q):
  path=cache_dir/(sha(q)+'.json')
  if not path.exists():
   obj=read(q)
   path.write_text(json.dumps(dict(job=q,result=obj)))
  val=json.loads(path.read_text())
  assert val['job']==q
  return val['result']
 uniq={sha(q):q for q in jobs}
 with cf.ThreadPoolExecutor(max_workers=5) as pool:
  list(pool.map(initialize,bases.values()))
  out=dict(zip(uniq,pool.map(get,uniq.values())))
 Path(src+'.out').write_text(json.dumps([out[sha(q)] for q in jobs]))
 print('local reads',src,len(jobs),len(uniq),flush=True)
if __name__=='__main__':batch(sys.argv[1])
