# Kandinsky 6

![Kandinsky 6 by Get Going Fast](https://raw.githubusercontent.com/gjnave/GGF-Kandinsky-6/main/Scene-Takes/assets/kandinsky-6.jpg)

Create video with synchronized sound from a text prompt or first frame. Compare up to four takes and save the one you want.

[**Download the Windows installer**](https://getgoingfast.pro/tools/kandinsky-6/) · [**Update Kandinsky 6**](#updating)

## Windows setup

Extract the member ZIP to a writable folder on an SSD. Double-click INSTALL.bat. Setup downloads the app, a private Python 3.12 environment, CUDA-enabled PyTorch and about 18 GB of verified model weights. Allow at least 45 GB free. Open RUN.bat beside INSTALL.bat after setup finishes.

## Updating

On your PC, open Settings and choose **Update Kandinsky 6**. Restart from the same RUN.bat to use the new revision. The launcher keeps earlier source versions and shares your models, projects and network settings across updates.

## Using the app

The Get Going Fast app-local backend runs ComfyUI model loading, conditioning,
sampling and decoding inside a private GPU worker. You get the ComfyUI
inference path in a standalone app, with the GGF interface on your PC or phone.
The CUDA 12.8 build targets NVIDIA RTX hardware. Render time varies by GPU,
available VRAM, resolution and number of takes.

Use Create to describe a scene and its sound. An optional first frame anchors
the shot. Pick the frame size closest to your image; other shapes are cropped
centrally. Enter dialogue one line per row and place [1], [2], etc. in the
scene description if you have more than one line. Choose the duration in seconds and select a preset or custom size.
The 5-second checkpoint uses 24 fps. Duration is rounded to the nearest frame.
Custom sides are entered in pixels. The backend aligns internal tiles and crops the output to your requested size. Memory and compute grow with size and duration. One take is fastest. Choose up to four for comparison,
then select a take to preview and download. Outputs stay in Scene-Takes/outputs.
Ctrl+Enter starts generation. Stop generation ends the current worker.

For phone access, choose the mode in Settings, save and restart. The PC stays
on while you use the phone. RUN.bat --phone enables a temporary HTTPS link
for this session. A blank remote password allows anyone holding the link to
use the app. Models are released when a job finishes.

Powered by Kandinsky 6 Lite Distilled, the Stubelius Director workflow and the
ComfyUI inference core. See Scene-Takes/vendor/NOTICES.txt for source credits.
