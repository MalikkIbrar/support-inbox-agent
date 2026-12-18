"""Tiny RAG: knowledge-base markdown files -> heading-sized chunks -> BM25 ranking. No external services."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

STOP = set("a an the and or of to in on for is are was were be been i we you your my our it this that with at by from as do does did can could would should will have has had not no if so but about please hello hi thanks thank regards".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 1]


@dataclass
class Chunk:
    source: str
    heading: str
    text: str


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.tokens = [Counter(tokenize(c.heading + " " + c.heading + " " + c.text)) for c in chunks]  # heading counts double
        self.lengths = [sum(t.values()) for t in self.tokens]
        self.avg = (sum(self.lengths) / len(self.lengths)) if chunks else 1.0
        df: Counter = Counter()
        for t in self.tokens:
            df.update(t.keys())
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    @classmethod
    def load(cls, directory: str) -> "KnowledgeBase":
        chunks: list[Chunk] = []
        for f in sorted(Path(directory).glob("*.md")):
            heading, buf = f.stem.replace("_", " "), []
            for line in f.read_text(encoding="utf-8").splitlines() + ["# __end__"]:
                if line.startswith("#"):
                    if buf and "".join(buf).strip():
                        chunks.append(Chunk(f.name, heading, "\n".join(buf).strip()))
                    heading, buf = line.lstrip("# ").strip(), []
                else:
                    buf.append(line)
        return cls(chunks)

    def search(self, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        """BM25 score, normalised to 0..1 against a perfect self-match so callers can threshold it."""
        q = tokenize(query)
        if not q or not self.chunks:
            return []
        k1, b = 1.5, 0.75
        scored = []
        for chunk, tf, ln in zip(self.chunks, self.tokens, self.lengths):
            s = sum(self.idf.get(w, 0) * (tf[w] * (k1 + 1)) / (tf[w] + k1 * (1 - b + b * ln / self.avg)) for w in set(q) if w in tf)
            scored.append((chunk, s))
        best_possible = sum(self.idf.get(w, 0) * (k1 + 1) / (1 + k1 * (1 - b)) for w in set(q)) or 1.0
        top = sorted(scored, key=lambda x: x[1], reverse=True)[:k]
        return [(c, min(1.0, s / best_possible)) for c, s in top if s > 0]
