"""Index the function library into a local Chroma collection.
Run once:  python kb/seed_kb.py
Uses Chroma's built-in default embeddings — no model download, no server.
This file is DONE so you have data to retrieve in A3."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings


def _parse_meta(text: str) -> dict:
    meta = {}
    for line in text.splitlines():
        line = line.strip().lstrip("/#").strip()
        for key in ("name", "layer", "purpose"):
            if line.lower().startswith(key + ":"):
                meta[key] = line.split(":", 1)[1].strip()
    return meta


def main():
    import chromadb
    kb = Path(settings().kb_dir)
    files = list(kb.rglob("*.py")) + list(kb.rglob("*.jsx"))
    client = chromadb.PersistentClient(path=settings().chroma_dir)
    try:
        client.delete_collection("functions")
    except Exception:
        pass
    col = client.create_collection("functions")

    docs, metas, ids = [], [], []
    for i, f in enumerate(files):
        text = f.read_text(encoding="utf-8")
        meta = _parse_meta(text)
        meta["path"] = str(f.relative_to(kb.parent))
        docs.append(f"{meta.get('name','')} — {meta.get('purpose','')}\n{text}")
        metas.append({"name": meta.get("name", f.stem),
                      "layer": meta.get("layer", "shared"),
                      "purpose": meta.get("purpose", ""),
                      "path": meta["path"]})
        ids.append(f"fn-{i}")
    col.add(documents=docs, metadatas=metas, ids=ids)
    print(f"Indexed {len(ids)} functions into '{settings().chroma_dir}' (collection 'functions').")


if __name__ == "__main__":
    main()
