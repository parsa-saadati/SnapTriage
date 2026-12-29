"""Create a clean Vercel source tree without credentials, local state or test fixtures."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = """
cloud/.python-version cloud/requirements.txt cloud/vercel.json cloud/prepare.mjs cloud/api/index.py
web/index.html web/tsconfig.json web/vite.config.mjs web/package.json web/package-lock.json
web/src/main.tsx web/src/views.tsx web/src/shared.tsx web/src/ocr.ts web/src/playground.ts web/src/style.css
playground/package.json playground/package-lock.json config/routes.json docs/product/catalog.json
snaptriage/__init__.py snaptriage/decision.py snaptriage/privacy.py snaptriage/routing.py
snaptriage/evidence.py snaptriage/visual_signals.py
""".split()


def sources():
    import json
    catalog = json.loads((ROOT / "docs/product/catalog.json").read_text(encoding="utf-8"))
    for name in FILES + ["docs/product/" + doc["path"] for doc in catalog.values()]:
        source = (ROOT / name).resolve()
        if not source.is_relative_to(ROOT) or ".." in Path(name).parts:
            raise ValueError(name)
        yield name.removeprefix("cloud/"), source.read_text(encoding="utf-8")


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=False)
    for name, contents in sources():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
