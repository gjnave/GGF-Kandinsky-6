"""Stage a pinned upstream snapshot and switch launchers only after validation."""
import json
import os
import re
import stat
import tempfile
from pathlib import Path, PurePosixPath
from shutil import copyfileobj
from threading import Lock
from urllib.request import Request, urlopen
from zipfile import ZipFile

LOCK = Lock()
HOSTS = (
    ("https://codeberg.org/api/v1/repos/Cognibuild/GGF-Kandinsky-6/branches/main",
     "https://codeberg.org/Cognibuild/GGF-Kandinsky-6/archive/{}.zip"),
    ("https://api.github.com/repos/gjnave/GGF-Kandinsky-6/branches/main",
     "https://codeload.github.com/gjnave/GGF-Kandinsky-6/zip/{}"),
)

def fetch(url):
    return urlopen(Request(url, headers={"User-Agent": "GGF-Kandinsky-6"}), timeout=45)

def update():
    if not os.environ.get("GGF_K6_HOME"):
        return "Use the member installer and launch RUN.bat to enable managed updates."
    if not LOCK.acquire(blocking=False):
        return "An update is already running."
    try:
        root = Path(os.environ["GGF_K6_HOME"])
        errors = []
        for api, archive in HOSTS:
            try:
                with fetch(api) as response:
                    commit = json.load(response)["commit"]
                revision = commit.get("sha") or commit.get("id")
                if not re.fullmatch("[a-f0-9]{40}", revision or ""):
                    raise ValueError("Invalid upstream revision")
                pointer = root / "active.txt"
                if pointer.read_text().strip() == revision:
                    return "Kandinsky 6 is up to date."
                folder = root / "versions" / revision
                if not (folder / ".complete").is_file():
                    stage = Path(tempfile.mkdtemp(prefix="stage-", dir=root / "versions"))
                    with fetch(archive.format(revision)) as stream, (stage / "snapshot.zip").open("wb") as out:
                        copyfileobj(stream, out)
                    with ZipFile(stage / "snapshot.zip") as z:
                        for entry in z.infolist():
                            parts = PurePosixPath(entry.filename).parts[1:]
                            if not parts or entry.is_dir():
                                continue
                            if any(p in (".","..") or ":" in p or "\\" in p for p in parts) or stat.S_ISLNK(entry.external_attr >> 16):
                                raise ValueError("Invalid source archive path")
                            target = stage.joinpath(*parts)
                            if not target.resolve().is_relative_to(stage):
                                raise ValueError("Invalid destination")
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with z.open(entry) as source, target.open("xb") as dest:
                                copyfileobj(source, dest)
                    for required in ("app.py","core_worker.py","models.json","release_update.py","requirements.txt"):
                        if not (stage / "Scene-Takes" / required).is_file():
                            raise ValueError("Incomplete source snapshot")
                    (stage / ".complete").write_text(revision)
                    stage.rename(folder)
                tmp = root / ("active-" + os.urandom(6).hex() + ".tmp")
                tmp.write_text(revision)
                os.replace(tmp, pointer)
                return "Update ready. Close the app and reopen RUN.bat."
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                errors.append(str(exc))
        return "Update could not finish. " + " / ".join(errors)
    finally:
        LOCK.release()
