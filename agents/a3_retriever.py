"""A3 · Knowledge Retriever
IN : state.requirement (already classified by A2)
OUT: {"retrieved": list[RetrievedFunction]}  — ranked, with citations

Hybrid retrieval over the seeded KB:
  1. semantic search via Chroma (collection "functions", default embeddings)
  2. keyword search via BM25 over the same corpus
  3. Reciprocal Rank Fusion (RRF) merges both rankings
  4. layer filter: frontend requirements see frontend code, backend see
     backend; "shared" sees everything (ambiguous → widest net)

Every result carries `path` — the genuine source citation A4's prompt shows.
Implementation is dependency-light and offline-safe: both indices are built
from the same documents Chroma already stores, so no extra model download.
"""
from pathlib import Path
from typing import Dict, List, Optional

import chromadb
from rank_bm25 import BM25Okapi

from config import settings
from schemas import RetrievedFunction
from state import GraphState

RRF_K = 60          # standard RRF constant (Cormack et al. 2009)
VECTOR_K = 8        # how many candidates each search returns before fusion
FINAL_K = 5         # results actually handed to the generator
_TOKEN_RE = None    # compiled lazily in _tokenize


def _tokenize(text: str) -> List[str]:
    """Lowercase alphanumeric word tokens — shared by query and corpus."""
    global _TOKEN_RE
    if _TOKEN_RE is None:
        import re
        _TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+")
    return _TOKEN_RE.findall(text.lower())


class _Corpus:
    """Documents + metadata loaded from the Chroma collection, plus a BM25
    index built on first use. Cached at module level so one process builds
    it once."""

    _cache: Optional["Corpus"] = None

    def __init__(self, documents: List[str], metadatas: List[dict], ids: List[str]):
        self.documents = documents
        self.metadatas = metadatas
        self.ids = ids
        self._bm25: Optional[BM25Okapi] = None

    @property
    def bm25(self) -> BM25Okapi:
        if self._bm25 is None:
            self._bm25 = BM25Okapi([_tokenize(d) for d in self.documents])
        return self._bm25


# alias so the type hint reads naturally
Corpus = _Corpus


def load_corpus(collection_name: str = "functions") -> _Corpus:
    """Load all docs+metadata from the seeded Chroma collection. Raises a
    clear error if kb/seed_kb.py hasn't been run."""
    if _Corpus._cache is not None:
        return _Corpus._cache
    client = chromadb.PersistentClient(path=settings().chroma_dir)
    try:
        col = client.get_collection(collection_name)
    except Exception as e:
        raise RuntimeError(
            f"Chroma collection '{collection_name}' not found — run "
            f"'python kb/seed_kb.py' first (original error: {e})") from e
    got = col.get(include=["documents", "metadatas"])
    corpus = _Corpus(documents=got["documents"], metadatas=got["metadatas"], ids=got["ids"])
    _Corpus._cache = corpus
    return corpus


def _vector_rank(query: str, k: int) -> List[int]:
    """Rank corpus indices by semantic similarity. Uses the same embedder
    Chroma seeded with (all-MiniLM-L6-v2 via its default embedding fn)."""
    import chromadb.utils.embedding_functions as ef
    corpus = load_corpus()
    client = chromadb.PersistentClient(path=settings().chroma_dir)
    col = client.get_collection("functions")
    res = col.query(query_texts=[query], n_results=min(k, len(corpus.documents)),
                    include=["metadatas"])
    # map returned ids back to corpus positions
    by_id = {cid: i for i, cid in enumerate(corpus.ids)}
    return [by_id[cid] for cid in res["ids"][0] if cid in by_id]


def _bm25_rank(query: str, k: int) -> List[int]:
    """Rank corpus indices by BM25 keyword score."""
    corpus = load_corpus()
    scores = corpus.bm25.get_scores(_tokenize(query))
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    return ranked[:k]


def _rrf_fuse(rank_a: List[int], rank_b: List[int]) -> List[int]:
    """Reciprocal Rank Fusion: score(i) = Σ 1/(k + rank_i) over each list."""
    scores: Dict[int, float] = {}
    for ranking in (rank_a, rank_b):
        for rank, idx in enumerate(ranking):
            scores[idx] = scores.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)
    return sorted(scores, key=lambda i: scores[i], reverse=True)


def _layer_allowed(result_layer: str, requirement_layer: str) -> bool:
    if requirement_layer in (None, "shared"):
        return True          # ambiguous → widest net
    if result_layer == "shared":
        return True          # shared helpers serve any layer
    return result_layer == requirement_layer


def to_retrieved_functions(indices: List[int], corpus: _Corpus,
                           requirement_layer: str) -> List[RetrievedFunction]:
    """Convert fused corpus indices into cited RetrievedFunction objects."""
    out: List[RetrievedFunction] = []
    seen_names = set()
    for idx in indices:
        if len(out) >= FINAL_K:
            break
        meta = corpus.metadatas[idx]
        if not _layer_allowed(str(meta.get("layer", "shared")), requirement_layer):
            continue
        name = str(meta.get("name", f"fn-{idx}"))
        if name in seen_names:       # idempotency: never hand the same fn twice
            continue
        seen_names.add(name)
        # make the citation resolvable from the project root:
        # meta["path"] is relative to the KB's parent (e.g. "functions/..."), so
        # join it onto kb_dir's parent to get "kb/functions/..."
        kb_parent = Path(settings().kb_dir).parent
        full_path = kb_parent / meta.get("path", "")
        out.append(RetrievedFunction(
            name=name,
            layer=meta.get("layer", "shared"),  # type: ignore[arg-type]
            path=full_path.as_posix(),
            signature=corpus.documents[idx].splitlines()[0] if corpus.documents[idx] else "",
            description=str(meta.get("purpose", "")),
            score=round(1.0 / (RRF_K + 1) * (len(out) + 1), 4),  # fusion score, normalized for ordering
        ))
    return out


def retrieve(requirement_text: str, requirement_layer: str,
             vector_k: int = VECTOR_K, bm25_k: int = VECTOR_K) -> List[RetrievedFunction]:
    """Full hybrid pipeline — callable standalone for tests (Step 4)."""
    corpus = load_corpus()
    v_rank = _vector_rank(requirement_text, vector_k * 2)   # over-fetch: fusion + filtering
    k_rank = _bm25_rank(requirement_text, bm25_k * 2)
    fused = _rrf_fuse(v_rank, k_rank)
    return to_retrieved_functions(fused, corpus, requirement_layer)


def run(state: GraphState) -> dict:
    """Graph node: hybrid search for state['requirement']."""
    req = state["requirement"]
    text = f"{req.title}. {req.description}"
    layer = req.layer or "shared"
    retrieved = retrieve(text, layer)
    return {"retrieved": retrieved}
