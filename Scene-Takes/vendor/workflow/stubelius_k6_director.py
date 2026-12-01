# Stubelius Ultimate Kandinsky 6 · The Director node: one 5 s shot, 1-4 seeds with sound
"""Stubelius K6 Director: what the video is.

One shot of 5 seconds (121 frames at 24 fps): an optional first frame (none = text to video), the video caption,
the spoken lines and the audio caption, the size and the seed. It renders 1-4 full seeds with sound through Kandinsky
Lab's nodes, the chain of their image-to-video+audio template:

    DualCLIPLoader (kandinsky5) -> Kandinsky6TextEncode (positive, negative)
    Kandinsky6EmptyLatent -> [VAEEncode of the first frame -> Kandinsky6ImageToVideoAudio]
    -> Kandinsky6Sampler -> [Kandinsky6RemoveReferenceLatent] -> VAEDecode + Kandinsky6AudioVAEDecode

and hands the seeds on as takes (K6_TAKES) to the Seed Previews and the Finish.

Spoken lines go into the video caption as <S>...<E>: line n replaces the marker [n] where the caption has one, and a
line without a marker goes at the end. The audio caption is its own field (Kandinsky 6 Text Encode wraps it in
<AUDCAP>...<ENDAUDCAP>).
"""
import logging
import re
import time

import comfy.model_management

from .stubelius_k6_common import FPS, FRAMES, SEED_MASK, SEED_STRIDE, has, run, send

log = logging.getLogger(__name__)

# The sizes on offer: width and height multiples of 16 (Kandinsky 6: sides divisible by 16, and the latent, an eighth
# of them, by the transformer's 2x2 patches), 121 = 4*30+1 frames. 864x480 is the model's own size (its max area).
SIZES = {
    "864x480 (landscape, native)": (864, 480),
    "480x864 (portrait)": (480, 864),
    "640x640 (square)": (640, 640),
    "1280x720 (landscape, large)": (1280, 720),
    "720x1280 (portrait, large)": (720, 1280),
}
NEGATIVE = ("Static, 2D cartoon, cartoon, 2d animation, paintings, images, worst quality, low quality, ugly, deformed, "
            "walking backwards")            # Kandinsky Lab's templates (CFG 1 doesn't use it)
BEAUTIFY = dict(max_tokens=1500, temperature=0.3, repetition_penalty=1.1)    # their templates' Beautify Prompt
MARKER = re.compile(r"\[\s*(\d{1,2})\s*\]")
SPEECH = re.compile(r"<S>(.*?)<E>", re.S)
CYRILLIC = re.compile(r"[\u0400-\u04ff]")
LETTER = re.compile(r"[^\W\d_]")
TEMPORAL, SPATIAL, PATCH = 4, 8, 2          # Kandinsky 6's latent factors and patch (their core contract)


def check_shape(width, height, length=FRAMES):
    """The rules Kandinsky 6 Empty Latent checks, up front: (reason or None)."""
    if width % 16 or height % 16:
        return f"{width}x{height}: width and height have to be multiples of 16"
    if (length - 1) % TEMPORAL:
        return f"{length} frames: the count has to be 4n+1"
    if (height // SPATIAL) % PATCH or (width // SPATIAL) % PATCH:
        return f"{width}x{height}: the latent has to divide into 2x2 patches"
    return None


for _name, (_w, _h) in SIZES.items():          # every size on offer is a valid one
    assert check_shape(_w, _h) is None, _name


def clean_line(text):
    """A spoken line as it goes between <S> and <E>: one line, no tags of its own."""
    text = re.sub(r"</?\s*[SE]\s*>", "", str(text or ""), flags=re.I)
    return " ".join(text.split()).strip()


def spoken(spoken_lines):
    """Every row of the spoken lines, numbered from 1 by its row (an empty row says nothing). Split as the window
    splits them, so a trailing empty row keeps its number."""
    rows = re.split(r"\r\n|\r|\n", str(spoken_lines or ""))
    return [] if rows == [""] else [clean_line(x) for x in rows]


def compile_caption(video_caption, spoken_lines):
    """The video caption with the spoken lines in it as <S>...<E>: (caption, {"placed": [...], "appended": [...],
    "unknown": [...]}) with line numbers from 1. js/stubelius_k6_director.js shows the same text as you type."""
    lines = spoken(spoken_lines)
    text = str(video_caption or "").strip()
    placed, unknown = [], []

    def put(m):
        n = int(m.group(1))
        if 1 <= n <= len(lines):
            if not lines[n - 1]:
                return ""                   # the marker of an empty row goes
            placed.append(n)
            return f"<S>{lines[n - 1]}<E>"
        unknown.append(n)
        return m.group(0)

    text = re.sub(r"[ \t]{2,}", " ", MARKER.sub(put, text)).strip()
    appended = [i + 1 for i, line in enumerate(lines) if line and i + 1 not in placed]
    if appended:
        tail = " ".join(f"<S>{lines[n - 1]}<E>" for n in appended)
        text = f"{text} {tail}" if text else tail
    return text, {"placed": sorted(set(placed)), "appended": appended, "unknown": sorted(set(unknown))}


def full_prompt(video, audio):
    """What Kandinsky 6 Text Encode builds from the two fields (for the compiled prompt output)."""
    return f"{video} <AUDCAP>{audio}<ENDAUDCAP>" if audio and audio.strip() else video


class StubeliusK6Director:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "models": ("K6_MODELS",),
                "setup": ("K6_SETUP",),
                "size": (list(SIZES), {"default": "864x480 (landscape, native)", "tooltip":
                    "864x480 is Kandinsky 6's own size. The large ones are above the area it was made for: slower, "
                    "and not tested by Kandinsky Lab. The first frame is cropped (or stretched) to it."}),
                "first_frame": ("STRING", {"default": "", "tooltip":
                    "A picture in ComfyUI's input folder (the window uploads it): the video starts on it. "
                    "Empty = text to video."}),
                "frame_fit": (["crop", "stretch"], {"default": "crop", "tooltip":
                    "How the first frame meets the size: centre crop, or stretch."}),
                "video_caption": ("STRING", {"multiline": True, "default": "", "tooltip":
                    "What happens in the shot: scene, subjects, action, camera. Put [1], [2] ... where the spoken "
                    "lines are said."}),
                "spoken_lines": ("STRING", {"multiline": True, "default": "", "tooltip":
                    "One spoken line per row. Line n goes into the video caption as <S>...<E> at its marker [n]; a "
                    "line without a marker goes at the end."}),
                "audio_caption": ("STRING", {"multiline": True, "default": "", "tooltip":
                    "What the shot sounds like: voices, sounds, music. Not the spoken words (they go above)."}),
                "negative_prompt": ("STRING", {"multiline": True, "default": NEGATIVE, "tooltip":
                    "Used by the non-distilled modes (CFG above 1); the distilled ones don't use it."}),
                "seed": ("INT", {"default": 0, "min": 0, "max": SEED_MASK, "control_after_generate": True, "tooltip":
                    "Seed 1's seed; seed i adds i-1 times 1000003."}),
            },
            "optional": {
                "image": ("IMAGE", {"tooltip": "A first frame from another node; it wins over the picture box."}),
                "takes_id": ("STRING", {"default": "", "tooltip":
                    "Names this Director's preview files (the window sets it)."}),
            },
            "hidden": {"unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("K6_TAKES", "STRING")
    RETURN_NAMES = ("takes", "prompt")
    FUNCTION = "run"
    CATEGORY = "Stubelius K6"

    def run(self, models, setup, size, first_frame, frame_fit, video_caption, spoken_lines, audio_caption,
            negative_prompt, seed, image=None, takes_id="", unique_id=None, frames=FRAMES):
        width, height = size if isinstance(size, tuple) else SIZES[size]
        bad = check_shape(width, height, frames)
        if bad:
            raise ValueError(f"[StubeliusK6Director] {bad}")
        caption, report = compile_caption(video_caption, spoken_lines)
        if report["unknown"]:
            log.warning("[StubeliusK6Director] the caption has marker(s) %s without a spoken line: left as typed",
                        report["unknown"])
        sound = str(audio_caption or "").strip()
        picture = image if image is not None else self._picture(first_frame)
        if not caption and not sound and picture is None:
            raise ValueError("[StubeliusK6Director] nothing to render yet: type what happens in the shot, or add a "
                             "first frame")
        s, m = setup, models
        count = int(s["seed_count"])

        # the beautifier (optional): once for every seed, with seed 1's seed
        beautified, note = None, None
        if s.get("beautify"):
            beautified, note = self._beautify(m, caption, sound, picture, int(seed),
                                              [x for x in spoken(spoken_lines) if x])
            if beautified:
                caption, sound = beautified[0], beautified[1]

        clip = m.clip()
        positive = run("Kandinsky6TextEncode", clip=clip, video_caption=caption, audio_caption=sound)[0]
        negative = run("Kandinsky6TextEncode", clip=clip, video_caption=str(negative_prompt or ""), audio_caption="")[0]
        vae = m.vae()
        reference = None
        if picture is not None:
            frame = picture[:1, :, :, :3]
            frame = run("ImageScale", image=frame, upscale_method="bilinear", width=width, height=height,
                        crop="center" if frame_fit != "stretch" else "disabled")[0]
            reference = run("VAEEncode", pixels=frame, vae=vae)[0]
        model = m.model()
        audio_vae = m.audio_vae()

        images, audio, seeds, seconds = [], [], [], []
        for i in range(count):
            sd = (int(seed) + i * SEED_STRIDE) & SEED_MASK
            send("seed", dict(node=unique_id, takes_id=takes_id, index=i, of=count, seed=sd, phase="start"))
            t0 = time.time()
            latent = run("Kandinsky6EmptyLatent", width=width, height=height, length=frames, fps=FPS, batch_size=1)[0]
            pos, neg = positive, negative
            if reference is not None:
                pos, neg, latent = run("Kandinsky6ImageToVideoAudio", positive=positive, negative=negative,
                                       empty_latent=latent, reference_latent=reference)[:3]
            sampled = self._sample(m, model, sd, s, pos, neg, latent, unique_id)
            if reference is not None:
                sampled = run("Kandinsky6RemoveReferenceLatent", joint_latent=sampled)[0]
            decoded = run("VAEDecode", samples=sampled, vae=vae)[0]
            if decoded.dim() == 5:
                decoded = decoded.reshape(-1, *decoded.shape[-3:])
            wave = run("Kandinsky6AudioVAEDecode", audio_vae=audio_vae, joint_latent=sampled)[0]
            images.append(decoded.cpu().float().contiguous())
            audio.append(wave)
            seeds.append(sd)
            seconds.append(time.time() - t0)
            send("seed", dict(node=unique_id, takes_id=takes_id, index=i, of=count, seed=sd, phase="done",
                              seconds=round(seconds[-1], 1)))
            log.info("[StubeliusK6Director] seed %d of %d (%d): %d frames %dx%d in %.0f s", i + 1, count, sd,
                     decoded.shape[0], decoded.shape[2], decoded.shape[1], seconds[-1])

        settings = {k: s[k] for k in ("mode", "steps", "cfg", "sampler", "scheduler", "audio_scaling", "magcache")}
        settings.update(size=size, width=width, height=height, frames=frames, fps=FPS, first_frame=picture is not None,
                        transformer=m.cfg["transformer"])
        takes = dict(kind="k6", takes_id=str(takes_id or ""), count=count,
                     images=images + [None] * (4 - count), audio=audio + [None] * (4 - count), seeds=seeds,
                     seconds=seconds, width=width, height=height, fps=FPS, settings=settings,
                     prompt=dict(video=caption, audio=sound, beautified=beautified is not None))
        text = full_prompt(caption, sound)
        ui = {"sk6_prompt": [{"video": caption, "audio": sound, "beautified": beautified is not None, "note": note,
                              "placed": report["placed"], "appended": report["appended"],
                              "unknown": report["unknown"]}]}
        return {"ui": ui, "result": (takes, text)}

    @staticmethod
    def _picture(first_frame):
        name = str(first_frame or "").strip()
        if not name:
            return None
        return run("LoadImage", image=name)[0]

    @staticmethod
    def _beautify(m, caption, sound, picture, seed, lines):
        """Kandinsky 6 Beautify Prompt (Qwen3.5-9B): ((video caption, audio caption, full prompt), note), or (None,
        note) when it can't run here or its answer can't be used: the render goes on with the captions as written.

        Two guards (test 11-04: the int8 Qwen3.5-9B answered an English request in Russian and translated the
        spoken line, although Kandinsky Lab's instructions forbid both): the spoken lines go back in exactly as
        typed, in their order; an answer whose count of lines doesn't match, or that is in Cyrillic when the
        captions aren't, is not used."""
        if not has("Kandinsky6BeautifyPrompt"):
            log.warning("[StubeliusK6Director] beautifier skipped: this kandinsky6 pack has no Beautify Prompt node")
            return None, "beautifier skipped: the kandinsky6 pack has no Beautify Prompt node"
        clip = m.beautifier()
        if clip is None:
            log.warning("[StubeliusK6Director] beautifier skipped: no beautifier model (Models node)")
            return None, "beautifier skipped: no beautifier model on the Models node"
        kwargs = dict(clip=clip, video_caption=caption, audio_caption=sound, enabled=True, seed=seed & SEED_MASK,
                      **BEAUTIFY)
        if picture is not None:
            kwargs["image"] = picture[:1, :, :, :3]
        video, audio, full = run("Kandinsky6BeautifyPrompt", **kwargs)[:3]
        log.info("[StubeliusK6Director] beautified prompt: %s", full)

        def cyrillic_share(text):
            letters = LETTER.findall(SPEECH.sub(" ", str(text or "")))
            return sum(1 for ch in letters if CYRILLIC.match(ch)) / max(1, len(letters))

        if cyrillic_share(caption + " " + sound) < 0.2 and cyrillic_share(video) > 0.3:
            note = "the beautifier answered in another language: your captions were used as written"
            log.warning("[StubeliusK6Director] %s", note)
            return None, note
        found = SPEECH.findall(video)
        if len(found) != len(lines):
            note = (f"the beautifier wrote {len(found)} spoken line(s) for your {len(lines)}: your captions were used "
                    "as written")
            log.warning("[StubeliusK6Director] %s", note)
            return None, note
        it = iter(lines)
        video = SPEECH.sub(lambda _m: f"<S>{next(it)}<E>", video)
        changed = [a for a, b in zip(found, lines) if " ".join(a.split()) != b]
        note = (f"{len(changed)} spoken line(s) put back as you typed them" if changed else None)
        if note:
            log.info("[StubeliusK6Director] %s", note)
        return (video, audio, full_prompt(video, audio)), note

    @staticmethod
    def _sample(m, model, seed, s, positive, negative, latent, node_id):
        """Kandinsky 6 Sampler (PiFlow for the distilled models, ComfyUI's sampler for the others). The live preview
        rides on ComfyUI's sampler only; if it breaks the sampling, the seed renders again without it."""
        kwargs = dict(seed=seed, steps=int(s["steps"]), cfg=float(s["cfg"]), sampler_name=s["sampler"],
                      scheduler=s["scheduler"], positive=positive, negative=negative, latent_image=latent,
                      denoise=1.0)
        watched = model if m.distilled or getattr(m, "no_preview", False) else m.preview(model, node_id)
        try:
            return run("Kandinsky6Sampler", model=watched, **kwargs)[0]
        except comfy.model_management.InterruptProcessingException:
            raise
        except Exception as e:
            if watched is model:
                raise
            m.no_preview = True
            log.warning("[StubeliusK6Director] the sampling failed with the live preview on (%s: %s): this seed renders "
                        "again without it", type(e).__name__, e)
            return run("Kandinsky6Sampler", model=model, **kwargs)[0]


NODE_CLASS_MAPPINGS = {"StubeliusK6Director": StubeliusK6Director}
NODE_DISPLAY_NAME_MAPPINGS = {"StubeliusK6Director": "Stubelius K6 Director"}
