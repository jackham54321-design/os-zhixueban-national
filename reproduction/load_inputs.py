"""Verify separately authorized course files before populating an empty source tree."""
from pathlib import Path
import argparse
import hashlib
import json

base = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path, help="Authorized input root containing web/ and backend/")
parser.add_argument("--web-only", action="store_true")
args = parser.parse_args()
root = args.root.resolve(strict=True)
manifest = json.loads((base / "reproduction/inputs.json").read_text(encoding="utf-8"))
def source(name):
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(name)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest[name]:
        raise ValueError("Input mismatch " + name)
    return data

files = [n for n in manifest if not args.web_only or n.startswith(("web/", "scripts/")) or n.endswith("/school_final_bank_v1.json")]
payload = {}
for name in files:
    dst = base / name
    if not dst.resolve().is_relative_to(base) or dst.exists() or dst.is_symlink():
        raise ValueError("Requires a fresh extraction " + name)
    payload[name] = source(name)
for name, data in payload.items():
    dst = base / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("xb") as stream:
        stream.write(data)
print("Verified and loaded", len(payload), "inputs. Do not redistribute this populated copy.")
