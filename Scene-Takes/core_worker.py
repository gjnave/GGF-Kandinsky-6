"""App-owned Comfy inference worker. stdin/stdout carry one JSON-line job."""
import contextlib
import json
import os
import sys
import time
import traceback
from pathlib import Path
from uuid import uuid4

from os import environ
DATA = Path(environ.get("GGF_K6_DATA", Path(__file__).resolve().parent))
APP = Path(__file__).resolve().parent
WIRE = sys.stdout
CORE = APP / "vendor/comfy_core"


def event(kind, **values):
    print(json.dumps({"event": kind, **values}), file=WIRE, flush=True)


def render(job):
    import numpy as np
    from PIL import Image, ImageOps

    sys.path[:0] = [str(CORE), str(APP / "vendor")]
    from comfy.cli_args import args
    args.lowvram = job.get("profile") == "Low VRAM"
    import torch
    if torch.cuda.get_device_capability() == (8, 9):
        try:
            from sageattention import sageattn
        except (ImportError, OSError):
            event("stage", text="Using standard ComfyUI attention")
        else:
            args.use_sage_attention = True
            event("stage", text="Using SageAttention on the Ada GPU")
    import folder_paths
    root = DATA / "models"
    folder_paths.models_dir = str(root)
    for category in ("diffusion_models", "text_encoders", "vae"):
        folder_paths.folder_names_and_paths[category] = ([str(root / category)], folder_paths.supported_pt_extensions)
    import nodes
    from kandinsky6.register import register
    from kandinsky6.nodes import NODE_CLASS_MAPPINGS
    from workflow.stubelius_k6_common import run
    from workflow import stubelius_k6_director as director
    from mux import mux_video_audio

    register()
    nodes.NODE_CLASS_MAPPINGS.update(NODE_CLASS_MAPPINGS)
    class VideoDecode(nodes.VAEDecodeTiled):
        def decode(self, vae, samples):
            event("stage", text="Decoding video in overlapping tiles")
            # This VAE returns inference tensors and normalizes its decoded tiles in place.
            with torch.inference_mode():
                return super().decode(vae, samples, tile_size=256, overlap=32, temporal_size=16, temporal_overlap=4)
    nodes.NODE_CLASS_MAPPINGS["VAEDecode"] = VideoDecode
    transformer = next(k.removeprefix("diffusion_models/") for k in json.loads((APP/"models.json").read_text()) if k.startswith("diffusion_models/"))
    class Models:
        distilled = True
        cfg = {"transformer": transformer}

        def clip(self):
            event("stage", text="Encoding the scene and sound")
            return run("DualCLIPLoader", clip_name1="qwen_2.5_vl_7b_fp8_scaled.safetensors",
                       clip_name2="clip_l.safetensors", type="kandinsky5", device="default")[0]

        def model(self):
            event("stage", text="Loading the Lite Distilled video model")
            return run("UNETLoader", unet_name=transformer, weight_dtype="default")[0]

        def vae(self):
            return run("VAELoader", vae_name="hunyuan_video_vae_bf16.safetensors")[0]

        def audio_vae(self):
            return run("Kandinsky6AudioVAELoader", tod_vae="v1-44.pth", bigvgan_dir="bigvgan_vocoder",
                       mode="44k", scaling_factor=0.417)[0]

    def on_seed(name, data):
        if name == "seed":
            event("stage", text=f"Take {data['index']+1} of {data['of']} · {data['phase']}")
    director.send = on_seed
    import comfy.utils
    def progress(value, total, *args, **kwargs):
        event("progress", step=value, total=total)
    comfy.utils.set_progress_bar_global_hook(progress)
    config = dict(mode="Lite distilled", steps=10, cfg=1., audio_scaling=0.417, magcache=False,
                  sampler="euler", scheduler="simple", seed_count=int(job["count"]))
    image = None
    if job.get("image"):
        with Image.open(job["image"]) as src:
            rgb = ImageOps.exif_transpose(src).convert("RGB")
            image = torch.from_numpy(np.asarray(rgb, dtype=np.float32)/255).unsqueeze(0)
    width, height = (int(side) for side in job["size"].split("x"))
    size = ((width + 15)//16*16, (height + 15)//16*16)
    target = job.get("output_frames",121)
    model_frames = 1 + 4 * ((target - 1 + 3) // 4)
    start = time.monotonic()
    with torch.no_grad():
        result = director.StubeliusK6Director().run(Models(), config, size, "", "centre crop", job["prompt"],
            job["lines"], job["sound"], director.NEGATIVE, job["seed"], image=image, frames=model_frames)
    takes, prompt = result["result"]
    files = []
    directory = DATA / "outputs" / job["id"]
    directory.mkdir(parents=True, exist_ok=True)
    for i, seed in enumerate(takes["seeds"]):
        clip = directory / f"take-{i+1}-{seed}-{uuid4().hex[:8]}.mp4"
        waveform = takes["audio"][i]
        top, left = (size[1]-height)//2, (size[0]-width)//2
        frames = takes["images"][i][:target,top:top+height,left:left+width].clamp(0,1).mul(255).round().byte().permute(3,0,1,2)
        samples = waveform["waveform"][0].float().cpu().mean(0).numpy()[:round(target*waveform["sample_rate"]/24)]
        mux_video_audio(frames,samples,clip,fps=24,audio_sample_rate=waveform["sample_rate"])
        files.append(str(clip))
    result = dict(files=files, seeds=takes["seeds"], seconds=round(time.monotonic()-start,1), prompt=prompt)
    (directory/"result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    event("result", **result)


if __name__ == "__main__":
    try:
        request = json.loads(sys.stdin.readline())
        with contextlib.redirect_stdout(sys.stderr):
            render(request)
    except Exception as error:
        traceback.print_exc(file=sys.stderr)
        event("error", text=str(error))
        sys.exit(1)
