"""Bundle a BloodX app into one offline HTML file.

The app's Blood package is built for WASI and embedded in the generic runtime, and the app's
own stylesheets and scripts are inlined after it. Run from this directory with the WASI
compiler set in BLOOD_CC and BLOOD_WASM_LD:

    python3 build.py
"""
from base64 import b64encode
from html import escape
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parent
CLOSING = re.compile(r"</(script|style)", re.IGNORECASE)


def inline(path):
    text = path.read_text(encoding="utf-8")
    if CLOSING.search(text):
        raise ValueError(f"{path} contains a closing </script> or </style> tag")
    return text


def bundle(app, output, title, styles=(), scripts=()):
    """Builds `app` (a package directory) and writes `output` with its styles and scripts inlined."""
    package = ROOT / app
    files = [package / name for name in (*styles, *scripts)]
    missing = [str(path) for path in files if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing app files: {', '.join(missing)}")

    subprocess.run(["blood", "build", "--target", "wasm32-wasip1", "-o", "engine.wasm"], cwd=package, check=True)
    runtime = inline(ROOT / "bloodx" / "runtime.js")
    if runtime.count("BLOOD_WASM_BASE64") != 1:
        raise ValueError("Expected one WebAssembly slot in runtime.js")
    wasm = b64encode((package / "engine.wasm").read_bytes()).decode("ascii")

    css = "".join(f"<style>\n{inline(package / name)}\n</style>\n" for name in styles)
    js = "".join(f"<script>\n{inline(package / name)}\n</script>\n" for name in scripts)
    page = (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)}</title>\n{css}</head>\n<body>\n<div id=\"app\"></div>\n"
        f"<script>\n{runtime.replace('BLOOD_WASM_BASE64', wasm)}\n</script>\n{js}</body>\n</html>\n"
    )
    (ROOT / output).write_text(page, encoding="utf-8")


if __name__ == "__main__":
    bundle("sequencer", "BloodX.html", "BloodX", styles=["style.css"], scripts=["audio.js"])
