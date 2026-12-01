import atexit
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

from os import environ
DATA = Path(environ.get("GGF_K6_DATA", Path(__file__).resolve().parent))
APP = Path(__file__).resolve().parent
LOCK = threading.Lock()
CONTROL = threading.RLock()
process = None
owner = None
last = "Ready"
shutdown = False


def stop(token=None):
    global last
    with CONTROL:
        if process is None or process.poll() is not None:
            return "No GPU worker is running."
        if token and owner != token:
            return "Another workspace is rendering."
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        last = "Stopped"
        return last


atexit.register(stop)


def run(token, prompt, photo, size, count, seed, sound, lines, profile, output_frames=121):
    global process, owner, last
    if not LOCK.acquire(blocking=False):
        raise ValueError("A render is already running.")
    try:
        if shutdown:
            raise ValueError("App is closing.")
        if not prompt.strip() and not photo:
            raise ValueError("Describe your scene or upload a first frame.")
        job_id = uuid4().hex
        directory = DATA / "outputs" / job_id
        directory.mkdir(parents=True)
        if photo:
            from PIL import Image
            with Image.open(photo) as img:
                img.verify()
            target = directory / ("first-frame" + Path(photo).suffix.lower())
            shutil.copyfile(photo,target)
            photo = str(target)
        job = dict(id=job_id,prompt=prompt,image=photo,size=size,count=int(count),seed=int(seed) if seed >= 0 else secrets.randbits(31),
                   sound=sound,lines=lines,profile=profile,output_frames=output_frames)
        (directory/"request.json").write_text(json.dumps(job,indent=2),encoding="utf-8")
        with (directory/"worker.log").open("w",encoding="utf-8") as log:
            with CONTROL:
                owner = token
                process = subprocess.Popen([sys.executable,"-u",str(APP/"core_worker.py")],cwd=APP,
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,encoding="utf-8",
                    env={**os.environ,"PYTHONUTF8":"1"}, creationflags=subprocess.CREATE_NO_WINDOW)
                child = process
            child.stdin.write(json.dumps(job)+"\n")
            child.stdin.close()
            last = "Loading the app-local ComfyUI backend"
            yield {"event":"stage","text":last}
            done = False
            for line in child.stdout:
                record = json.loads(line)
                kind = record["event"]
                if kind == "error":
                    raise RuntimeError(record["text"])
                last = record.get("text") or (f"Sampling {record['step']}/{record['total']}" if kind=="progress" else "Finished")
                if kind in ("stage","progress"):
                    print(time.strftime("%H:%M:%S"),last,file=log,flush=True)
                done |= kind == "result"
                yield record
            if child.wait() or not done:
                raise RuntimeError("Render stopped. See " + str(directory/"worker.log"))
    finally:
        with CONTROL:
            if process and process.poll() is None:
                stop()
            process = owner = None
        LOCK.release()
