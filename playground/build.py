"""Assemble the public site from explicit inputs. Never publish a repository checkout."""
from base64 import b64encode
from hashlib import sha256
import gzip
import json
from pathlib import Path
import shutil
import time
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SITE = HERE / "dist"
RUNTIME = SITE / "runtime"
LIBS = HERE / "node_modules"
PY = LIBS / "pyodide"


def download(name, version, checksum):
    cache = HERE / ".cache" / name
    cache.parent.mkdir(exist_ok=True)
    if not cache.is_file() or sha256(cache.read_bytes()).hexdigest() != checksum:
        for i in range(3):
            try:
                with urlopen(f"https://cdn.jsdelivr.net/pyodide/v{version}/full/{name}", timeout=45) as r:
                    data = r.read()
                if sha256(data).hexdigest() != checksum:
                    raise ValueError(f"Unexpected digest for {name}")
                cache.write_bytes(data)
                break
            except OSError:
                if i == 2:
                    raise
                time.sleep(2**i)
    shutil.copyfile(cache, RUNTIME / name)


def assemble():
    RUNTIME.mkdir(exist_ok=True, parents=True)
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"):
        shutil.copyfile(PY / name, RUNTIME / name)
    # Serve the standard library as a module so file handlers never treat it as a download.
    library = (RUNTIME / "python_stdlib.zip").read_bytes()
    (RUNTIME / "stdlib.mjs").write_text("export default " + json.dumps(b64encode(library).decode()))
    (RUNTIME / "python_stdlib.zip").unlink()
    version = json.loads((PY / "package.json").read_text())["version"]
    packages = json.loads((PY / "pyodide-lock.json").read_text())["packages"]
    pending, done = {"pydantic"}, set()
    while pending:
        key = pending.pop()
        item = packages[key]
        download(item["file_name"], version, item["sha256"])
        done.add(key)
        pending.update(x.replace("_", "-") for x in item["depends"] if x.replace("_", "-") not in done)
    for name in ("tesseract.js/dist/tesseract.min.js", "tesseract.js/dist/worker.min.js",
                 "tesseract.js-core/tesseract-core-lstm.wasm.js"):
        shutil.copyfile(LIBS / name, RUNTIME / Path(name).name)
    for lang in ("fas", "eng"):
        file = f"{lang}.traineddata.gz"
        model = LIBS / "@tesseract.js-data" / lang / "4.0.0_best_int" / file
        (RUNTIME / f"{lang}.traineddata").write_bytes(gzip.decompress(model.read_bytes()))
    for lib in ("pyodide", "tesseract.js", "tesseract.js-core"):
        for license_file in (LIBS / lib).glob("LICENSE*"):
            shutil.copyfile(license_file, RUNTIME / (lib + "-LICENSE.txt"))

    catalog = ROOT / "docs/product"
    documents = json.loads((catalog / "catalog.json").read_text(encoding="utf-8"))
    for key, doc in documents.items():
        doc["body"] = (catalog / doc["path"]).read_text(encoding="utf-8")
        doc.update(doc_id=key, chunk_id=f"{key}:{doc['version']}:0")
    sources = {f"snaptriage/{name}.py": (ROOT / f"snaptriage/{name}.py").read_text(encoding="utf-8")
               for name in ("__init__", "decision", "routing", "privacy", "evidence", "visual_signals")}
    sources["config/routes.json"] = (ROOT / "config/routes.json").read_text(encoding="utf-8")
    bundle = dict(sources=sources, documents=list(documents.values()),
                  entry=(HERE / "analyze.py").read_text(encoding="utf-8"))
    (RUNTIME / "core.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    shutil.copyfile(HERE / "worker.mjs", RUNTIME / "worker.mjs")
    html = SITE / "index.html"
    policy = ("default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; "
              "font-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
              "worker-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'")
    html.write_text(html.read_text(encoding="utf-8").replace("<head>", f"""<head>
    <meta http-equiv="Content-Security-Policy" content="{policy}">
    <meta name="referrer" content="no-referrer">
    <script defer src="./runtime/tesseract.min.js"></script>"""), encoding="utf-8")
    (SITE / ".nojekyll").touch()


if __name__ == "__main__":
    assemble()
