"""Resumable pinned downloads. Each completed range is flushed before checkpointing."""
import concurrent.futures
import hashlib
import json
import os
import shutil
import time
import urllib.request
from pathlib import Path

from os import environ
DATA = Path(environ.get("GGF_K6_DATA", Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT/'models.json').read_text())
CHUNK = 16 * 1024**2

def digest(path):
    with path.open('rb') as stream:
        h=hashlib.sha256()
        for part in iter(lambda:stream.read(8*1024**2), b''):
            h.update(part)
        return h.hexdigest()

def install(name, spec):
    path = DATA/'models'/name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.stat().st_size == spec['size'] and digest(path)==spec['sha256']:
            print('Verified', name, flush=True)
            return
        raise RuntimeError(f'Existing file differs from the manifest: {path}. Choose a backup name and rerun setup.')
    partial=path.with_suffix('.part')
    state=path.with_suffix('.ranges.json')
    size=spec['size']
    complete=set(json.loads(state.read_text()) if state.exists() and partial.exists() and partial.stat().st_size==size else [])
    if not partial.exists():
        free = shutil.disk_usage(path.parent).free
        if free < size + 1024**3:
            raise RuntimeError(f'{name} requires {size / 1024**3:.1f} GiB plus working space; {free / 1024**3:.1f} GiB available.')
        with partial.open('xb') as f:
            f.truncate(size)
    def fetch(start):
        end=min(size,start+CHUNK)-1
        for attempt in range(5):
            try:
                req=urllib.request.Request(f"{spec['url']}?offset={start}&attempt={attempt}",headers={'Range':f'bytes={start}-{end}'})
                with urllib.request.urlopen(req,timeout=90) as res:
                    if not (res.status==200 and start==0 and end+1==size) and (res.status!=206 or res.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}'):
                        raise IOError('Unexpected HTTP range')
                    data=res.read(end-start+2)
                if len(data)!=end-start+1: raise IOError('Incomplete range')
                with partial.open('r+b') as f:
                    f.seek(start); f.write(data); f.flush(); os.fsync(f.fileno())
                return start
            except OSError:
                if attempt==4: raise
                time.sleep(2**attempt)
    chunks=range(0,size,CHUNK)
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures=[pool.submit(fetch,k) for k in chunks if k not in complete]
        for task in concurrent.futures.as_completed(futures):
            complete.add(task.result())
            tmp=state.with_suffix('.tmp')
            tmp.write_text(json.dumps(sorted(complete))); os.replace(tmp,state)
            print(f'{name}: {len(complete)}/{len(chunks)} ranges',flush=True)
    if digest(partial)!=spec['sha256']:
        suffix=str(time.time_ns())
        partial.rename(str(partial)+'.unverified-'+suffix)
        state.rename(str(state)+'.unverified-'+suffix)
        raise RuntimeError('Failed SHA-256; data preserved. Retry setup.')
    partial.rename(path)

if __name__=='__main__':
    import msvcrt
    directory = DATA / "models"
    directory.mkdir(exist_ok=True)
    with (directory / ".install.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        for name, spec in MANIFEST.items():
            install(name, spec)
