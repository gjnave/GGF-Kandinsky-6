[![Kandinsky 6 artwork](https://getgoingfast.pro/assets/images/kandinsky-6.jpg)](https://getgoingfast.pro/tools/kandinsky-6/)

# [Kandinsky 6](https://getgoingfast.pro/tools/kandinsky-6/)

Make video with synchronized sound from a prompt or first frame.

[Packaged Windows edition and support](https://getgoingfast.pro/tools/kandinsky-6/)

## Manual setup

Use 64-bit Windows, an appropriate NVIDIA driver and Python 3.12 with the Windows Python launcher. Open Command Prompt in the extracted source directory. Use a fresh environment or reactivate an existing one.

~~~bat
cd Scene-Takes
py -3.12 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install torch==2.10.0 torchvision==0.25.0 torchaudio==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt
~~~

The optional acceleration.txt lists SageAttention dependencies. Use standard attention if these are unavailable.

## Run

In the same directory with the environment active, run the following command.

~~~bat
python app.py
~~~

Select Install / verify models in Settings. Allow 18 GB for weights. Start with one short take. Low VRAM is available.

Keep models, projects, settings and outputs when updating. Compare revisions in a separate folder before replacing source.

## Credits and terms

Uses the Stubelius workflow, Kandinsky 6 nodes, ComfyUI and audio components. See Scene-Takes/vendor and models.json.

See LICENSE and NOTICE.md. Model providers set their own conditions. No model weights are included.
