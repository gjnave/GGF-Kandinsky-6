import argparse
import base64
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from uuid import uuid4

import gradio as gr

import core_runtime as runtime
import network_settings as net

from os import environ
DATA = Path(environ.get("GGF_K6_DATA", Path(__file__).resolve().parent))
APP = Path(__file__).resolve().parent
STATE = DATA / "workspaces"
STATE.mkdir(exist_ok=True)
MODES = {"Local only":"local","Local network (same Wi-Fi)":"lan","Temporary public link":"public"}
FORMATS = {"Landscape":"864x480","Portrait":"480x864","Square":"640x640"}
ACCESS = {"url":"Local only"}
CLOSE = threading.Event()
CSS = (APP/"assets/brand.css").read_text(encoding="utf-8") + """
@media(max-width:680px){
.app-shell {width:100%!important;margin:0!important;padding:4px!important}
.ggf-hero{display:grid!important;grid-template-columns:minmax(0,1fr) 62px;gap:8px}
.ggf-hero-logo{display:block!important;width:62px!important;height:62px!important;grid-column:2;grid-row:1}
.ggf-hero-slogan{display:block!important;grid-column:1/-1;grid-row:2;text-align:left;font-size:1rem}
}
"""
LOGO = base64.b64encode((APP/"assets/ggf-brain-logo.png").read_bytes()).decode()
try:
    gpu = subprocess.check_output(["nvidia-smi","--query-gpu=memory.total","--format=csv,noheader,nounits"],text=True,
                                  creationflags=subprocess.CREATE_NO_WINDOW,timeout=6).splitlines()[0]
    CAPACITY = f"{round(int(gpu)/1024)} GB"
except Exception:
    CAPACITY = "GPU capacity unavailable"

def header(profile):
    return f"""<header class="ggf-hero"><div class="ggf-hero-copy"><div class="ggf-kicker">GET GOING FAST · LOCAL AI</div>
<h1>Kandinsky 6</h1><p>Create video takes with sound from a prompt or first frame.</p>
<div class="ggf-profile">Running mode: {profile} · {CAPACITY}</div>
<nav class="ggf-links"><a href="https://getgoingfast.pro" target="_blank" rel="noopener">GetGoingFast.pro ↗</a>
<a href="https://www.youtube.com/@TheAIHobbyGuy" target="_blank" rel="noopener">TheAIHobbyGuy ↗</a></nav></div>
<div class="ggf-hero-slogan">Your Time Is Limited.<br><strong>Get Going Fast.</strong></div>
<img class="ggf-hero-logo" alt="Get Going Fast brain logo" src="data:image/png;base64,{LOGO}"></header>"""

def model_status():
    missing = [name for name,s in json.loads((APP/"models.json").read_text()).items()
               if not (DATA/"models"/name).is_file() or (DATA/"models"/name).stat().st_size != s["size"]]
    return "Model files ready" if not missing else f"Open Settings to download or verify models. {len(missing)} model files missing or incomplete."

def workspace(token):
    if not re.fullmatch("[a-f0-9]{32}",token or ""):
        raise ValueError("Reload this page to open your workspace.")
    return STATE / (token+".json")

def save(token, data):
    path=workspace(token)
    temp=path.with_suffix("."+uuid4().hex+".tmp")
    temp.write_text(json.dumps(data),encoding="utf-8")
    os.replace(temp,path)

def restore(token):
    token = token if re.fullmatch("[a-f0-9]{32}",token or "") else uuid4().hex
    path=workspace(token)
    data=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    files=[f for f in data.get("files",[]) if Path(f).is_file()]
    choices=[f"Take {i+1}" for i in range(len(files))]
    choice=data.get("winner")
    if choice not in choices:
        choice=choices[0] if choices else None
    return (token,data.get("prompt",""),data.get("photo"),data.get("layout","Landscape"),data.get("count",1),
            data.get("seed",-1),data.get("sound",""),data.get("lines",""),data.get("profile","Balanced"),files,
            gr.update(choices=choices,value=choice),select_take(files,choice),data.get("seconds",5),data.get("width",864),data.get("height",480))

def generate(token,prompt,photo,layout,count,seed,sound,lines,profile,seconds=5,width=864,height=480):
    workspace(token)
    if not prompt.strip() and not photo:
        raise gr.Error("Enter a scene or upload a first frame.")
    if runtime.LOCK.locked():
        raise gr.Error("A render is already running.")
    if seconds is None or not math.isfinite(seconds) or seconds <= 0:
        raise gr.Error("Enter a positive duration in seconds.")
    output_frames=max(1,math.floor(seconds*24+0.5))
    if layout == "Custom":
        if any(v is None or not math.isfinite(v) or v<1 or int(v)!=v for v in (width,height)):
            raise gr.Error("Enter positive whole-pixel dimensions.")
        size=f"{int(width)}x{int(height)}"
    else:
        size=FORMATS[layout]
    start=time.monotonic()
    yield gr.update(interactive=False,value="Generating…"),"Starting…",[],gr.update(choices=[],value=None),None
    files=[]
    try:
        for event in runtime.run(token,prompt,photo,size,count,seed,sound,lines,profile,output_frames):
            if event["event"]=="result":
                files=event["files"]
                request=json.loads((Path(files[0]).parent/"request.json").read_text())
                save(token,dict(prompt=prompt,photo=request["image"],layout=layout,count=count,seed=seed,sound=sound,
                                lines=lines,profile=profile,files=files,seconds=seconds,width=width,height=height))
            else:
                yield gr.skip(),f"{int(time.monotonic()-start)}s · {runtime.last}",gr.skip(),gr.skip(),gr.skip()
        choices=[f"Take {i+1}" for i in range(len(files))]
        seeds=", ".join(str(s) for s in json.loads((Path(files[0]).parent/"result.json").read_text())["seeds"])
        yield gr.update(interactive=True,value="Generate video"),f"Finished in {time.monotonic()-start:.1f}s · Seeds {seeds}",files,gr.update(choices=choices,value=choices[0]),files[0]
    except Exception as err:
        yield gr.update(interactive=True,value="Generate video"),str(err),[],gr.update(choices=[],value=None),None

def select_take(files, choice):
    if not choice or not files:
        return None
    return files[int(choice.split()[-1])-1]

def keep_take(token, choice):
    path=workspace(token)
    if not path.is_file() or not choice:
        raise gr.Error("Generate and select a take first.")
    data=json.loads(path.read_text(encoding="utf-8"))
    if choice not in [f"Take {i+1}" for i in range(len(data["files"]))]:
        raise gr.Error("Select a take from your latest render.")
    data["winner"]=choice
    save(token,data)
    return f"{choice} saved as your winner. Use the video download control to keep the MP4."

def shutdown(confirm):
    with runtime.CONTROL:
        if runtime.LOCK.locked(): return "A render is running."
        if not confirm: return "Confirm that the PC must restart the app."
        runtime.shutdown=True
        threading.Timer(1.5,CLOSE.set).start()
        return "Closing Kandinsky 6."

def build(remote=False):
    with gr.Blocks(title="Kandinsky 6 · Get Going Fast") as demo, gr.Column(elem_classes="app-shell"):
        hero=gr.HTML(header("Balanced"),elem_id="ggf-hero-block")
        token=gr.Textbox(visible=False)
        files=gr.State([])
        with gr.Tab("Create"):
            with gr.Row():
                with gr.Column():
                    prompt=gr.Textbox(label="Scene and motion",lines=3)
                    photo=gr.Image(label="First frame (optional)",type="filepath",sources=["upload"],height=200)
                    with gr.Row():
                        layout=gr.Dropdown([*FORMATS,"Custom"],value="Landscape",label="Frame size")
                        count=gr.Dropdown([1,2,3,4],value=1,label="Number of takes")
                    seconds=gr.Number(value=5,label="Duration (seconds)",info="24 fps. Five seconds is the checkpoint default. Larger or longer shots use more memory.")
                    with gr.Row(visible=False) as custom:
                        width=gr.Number(value=864,precision=0,label="Width (pixels)")
                        height=gr.Number(value=480,precision=0,label="Height (pixels)")
                    layout.change(lambda choice:gr.update(visible=choice=="Custom"),layout,custom,queue=False)
                    with gr.Accordion("Sound, dialogue and seed",open=False):
                        sound=gr.Textbox(label="Sound direction")
                        lines=gr.Textbox(label="Spoken lines",info="One line per row. Use [1], [2] in the scene to place each line.")
                        seed=gr.Number(value=-1,precision=0,label="Seed (−1 for random)")
                    go=gr.Button("Generate video",variant="primary",elem_id="scene-generate")
                    stop=gr.Button("Stop generation")
                    status=gr.Textbox(label="Activity",value="Ready",interactive=False)
                with gr.Column():
                    pick=gr.Radio(choices=[],label="Preview or download a take")
                    clip=gr.Video(label="Selected take",interactive=False)
                    winner=gr.Button("Keep selected take")
        with gr.Tab("Settings"):
            gr.Markdown("### Models\nUse Install / verify models below. Your PC runs every shot, including when you use your phone.")
            inventory=gr.Markdown(model_status())
            if not remote:
                def fetch_models():
                    if not runtime.LOCK.acquire(blocking=False):
                        raise gr.Error("Wait for the active job first.")
                    try:
                        runtime.stop()
                        import sys
                        with subprocess.Popen([sys.executable,"-u",str(APP/"download_models.py")],
                            cwd=APP,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding="utf8",errors="replace") as task:
                            for line in task.stdout:
                                yield line.strip()
                            if task.wait():
                                raise gr.Error("Download failed. Resume in Settings.")
                        yield model_status()
                    finally:
                        runtime.LOCK.release()
                gr.Button("Install / verify models").click(fetch_models,outputs=inventory)
            profile=gr.Radio(["Balanced","Low VRAM"],value="Balanced",label="Memory profile")
            gr.Markdown("**GGF embedded ComfyUI backend** · Kandinsky 6 runs ComfyUI’s model loaders, sampler and video decoder directly in its own GPU worker. You get the ComfyUI inference path in a standalone app. No separate ComfyUI installation or server is required.")
            free=gr.Button("Release models / free GPU memory")
            info=gr.Textbox(label="System status",interactive=False)
            gr.Markdown("### Phone access")
            link=gr.Textbox(label="Current phone address",interactive=False)
            if not remote:
                def update(): return "Close the app and follow README.md to update."
                gr.Button("How to update").click(update, outputs=info, concurrency_limit=1)
                settings=net.read_settings()
                mode=gr.Dropdown(list(MODES),value=next(k for k,v in MODES.items() if v==settings["mode"]),label="Phone access")
                user=gr.Textbox(label="Remote username",value=settings["username"])
                password=gr.Textbox(label="Remote password",type="password",info="Leave blank to turn off remote login.")
                def save_access(m,u,p):
                    net.save_settings(MODES[m],u,p)
                    return "Saved. Restart with the README launch command to apply."
                gr.Button("Save phone settings").click(save_access,[mode,user,password],info)
            confirm=gr.Checkbox(label="I understand that restart requires access to the PC.")
            gr.Button("Stop server").click(shutdown,confirm,info,queue=False)
        gr.Markdown("**GGF standalone engine** · Built for ComfyUI-speed generation. Kandinsky 6 runs the ComfyUI sampler directly on your GPU.\n\nPowered by Kandinsky 6 Lite Distilled and the Stubelius workflow.")
        profile.change(header,profile,hero,queue=False)
        free.click(lambda:"A render is running." if runtime.LOCK.locked() else "GPU worker released. Models reload on the next render.",outputs=info,queue=False)
        stop.click(runtime.stop,token,status,queue=False)
        go.click(generate,[token,prompt,photo,layout,count,seed,sound,lines,profile,seconds,width,height],[go,status,files,pick,clip],concurrency_limit=None,api_name="generate")
        pick.input(select_take,[files,pick],clip,queue=False)
        winner.click(keep_take,[token,pick],status,queue=False)
        demo.load(restore,token,[token,prompt,photo,layout,count,seed,sound,lines,profile,files,pick,clip,seconds,width,height],
          js="""()=>{let k='ggf-scene-workspace',v=localStorage.getItem(k);if(!v){v=crypto.randomUUID().replaceAll('-','');localStorage.setItem(k,v)}if(!window.sceneShortcut){window.sceneShortcut=true;document.addEventListener('keydown',e=>{let b=document.querySelector('#scene-generate');if(e.ctrlKey&&e.key==='Enter'&&!e.repeat&&b&&b.offsetParent&&!b.disabled){e.preventDefault();b.click()}})}return [v]}""")
        demo.load(lambda:ACCESS["url"],outputs=link)
    return demo.queue()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--phone",action="store_true")
    opts=parser.parse_args()
    settings=net.read_settings()
    mode="public" if opts.phone else settings["mode"]
    auth=(lambda u,p:net.verify_login(u,p,settings)) if settings["digest"] else None
    views = iter((False, True))
    theme = gr.themes.Base().set(body_background_fill="#07101f",body_background_fill_dark="#07101f",
        block_background_fill="#111c2f",block_background_fill_dark="#111c2f",
        input_background_fill="#091425",input_background_fill_dark="#091425",
        block_label_text_color="#e8eef9",block_label_text_color_dark="#e8eef9",
        body_text_color="#e8eef9",body_text_color_dark="#e8eef9",
        button_primary_background_fill="#f5b942",button_primary_background_fill_dark="#f5b942",
        button_primary_text_color="#091425",button_primary_text_color_dark="#091425")
    local,remote,url,remote_url=net.launch_access_servers(lambda:build(next(views)),
        mode=mode,preferred_port=7888,auth=auth,css=CSS,theme=theme,allowed_paths=[str(DATA/"outputs")])
    if remote_url:
        ACCESS["url"]=remote_url
        if mode=="lan":
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1",80))
                ACCESS["url"]=remote_url.replace("127.0.0.1",s.getsockname()[0]).replace("0.0.0.0",s.getsockname()[0])
    import webbrowser
    if os.environ.get("GGF_OPEN_BROWSER")=="1":webbrowser.open(url)
    print("Phone access:",ACCESS["url"],flush=True)
    try: CLOSE.wait()
    finally:
        if remote: remote.close()
        local.close()

if __name__=="__main__":
    main()
