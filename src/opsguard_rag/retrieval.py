"""Small in-memory BM25 index built exclusively from document text."""

import math
import re
import unicodedata
from collections import Counter

from opsguard_eval.models import Document

from .models import RetrievalConfig, RetrievedChunk

# Function words are excluded, but negations and financial terms are retained.
STOP_WORDS = frozenset(
    "a an the is are be been was were what which how when where who "
    "do does did can could would should must may of to for from in on at by "
    "and or with as it its an this that their there i my we our you your".split()
)


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold())
    return [token for token in tokens if token not in STOP_WORDS]


class BM25Retriever:
    """Deterministic BM25 (k1=1.5, b=0.75) with stable chunk-ID tie breaks."""

    def __init__(self, documents: list[Document]) -> None:
        if not documents:
            raise ValueError("cannot index an empty corpus")
        self.documents = {d.document_id for d in documents}
        if len(self.documents) != len(documents):
            raise ValueError("duplicate document IDs")
        self.chunks = [(d.document_id, chunk) for d in documents for chunk in d.chunks]
        ids = [chunk.chunk_id for _, chunk in self.chunks]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate chunk IDs")
        if any(not d.synthetic for d in documents):
            raise ValueError("only synthetic documents are supported in this project")
        self.terms = [Counter(tokenize(chunk.text)) for _, chunk in self.chunks]
        self.lengths = [sum(terms.values()) for terms in self.terms]
        self.average_length = sum(self.lengths) / len(self.lengths) or 1.0
        frequency: Counter[str] = Counter()
        for terms in self.terms:
            frequency.update(terms.keys())
        count = len(self.chunks)
        self.idf = {
            term: math.log(1 + (count - n + 0.5) / (n + 0.5)) for term, n in frequency.items()
        }

    def retrieve(self, question: str, config: RetrievalConfig) -> list[RetrievedChunk]:
        if not question.strip():
            raise ValueError("question must not be blank")
        allowed = set(config.document_ids) if config.document_ids is not None else self.documents
        if unknown := allowed - self.documents:
            raise ValueError(f"unknown document filter IDs: {sorted(unknown)}")
        query = set(tokenize(question))
        ranked = []
        for (doc_id, chunk), terms, length in zip(
            self.chunks, self.terms, self.lengths, strict=True
        ):
            if doc_id not in allowed:
                continue
            score = 0.0
            for term in sorted(query & terms.keys()):
                frequency = terms[term]
                score += (
                    self.idf[term]
                    * frequency
                    * 2.5
                    / (frequency + 1.5 * (0.25 + 0.75 * length / self.average_length))
                )
            if score > config.min_score:
                ranked.append(
                    RetrievedChunk(
                        document_id=doc_id, chunk_id=chunk.chunk_id, text=chunk.text, score=score
                    )
                )
        return sorted(ranked, key=lambda chunk: (-chunk.score, chunk.chunk_id))[: config.top_k]
