# name: save_upload
# layer: backend
# purpose: Save an uploaded file to a target directory, returning its path.
from pathlib import Path
def save_upload(data: bytes, filename: str, target_dir: str = "./uploads") -> str:
    p = Path(target_dir); p.mkdir(parents=True, exist_ok=True)
    dest = p / filename; dest.write_bytes(data); return str(dest)
