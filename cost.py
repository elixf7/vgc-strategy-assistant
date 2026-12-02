"""Response cache for the VGC RAG API (DATA 790 Final Project, cost optimization).

A defended Self-RAG answer takes 5 to 8 model calls. When a user asks a question that was
already answered, or a reworded version of it, the cache returns the earlier answer with
no model calls. Follows the Lab 3 PromptCache and SemanticCache exercises.
"""

# imports
import hashlib

import numpy as np

import rag_system as rag
import security as sec

# Reworded questions above this cosine similarity count as the same question
SIMILARITY_THRESHOLD = 0.95
MAX_ENTRIES = 500  # oldest answers are dropped first, so memory stays bounded


class ResponseCache:
    """Exact match cache with a semantic (embedding) fallback, kept in memory on each replica."""

    def __init__(self, threshold=SIMILARITY_THRESHOLD, max_entries=MAX_ENTRIES):
        self.threshold = threshold
        self.max_entries = max_entries
        self.results = {}  # question key -> pipeline result
        self.vectors = []  # (question key, embedding) for the semantic lookup

    def _normalize(self, question):
        """Clean and redact the question first, so PII is never stored or sent for embedding."""
        question, _ = sec.redact_pii(sec.clean_input(question))
        # Lowercase and collapse spaces so small formatting differences still match exactly
        return " ".join(question.lower().split())

    def _key(self, text):
        return hashlib.sha256(text.encode()).hexdigest()

    def get(self, question):
        """Look up a question. Returns (result or None, "exact" / "semantic" / "miss", embedding)."""
        text = self._normalize(question)
        key = self._key(text)
        if key in self.results:
            return self.results[key], "exact", None

        # One embedding call (about $0.000001) instead of a full Self-RAG run
        vector = np.array(rag.embeddings.embed_query(text))
        if self.vectors:
            stored = np.array([v for _, v in self.vectors])
            sims = stored @ vector / (np.linalg.norm(stored, axis=1) * np.linalg.norm(vector))
            best = int(np.argmax(sims))
            if sims[best] >= self.threshold:
                return self.results[self.vectors[best][0]], "semantic", vector
        return None, "miss", vector

    def put(self, question, vector, result):
        """Store an answer. Only call this for answers that passed every security layer."""
        key = self._key(self._normalize(question))
        if key in self.results:
            return
        if len(self.results) >= self.max_entries:
            old_key, _ = self.vectors.pop(0)
            del self.results[old_key]
        self.results[key] = result
        self.vectors.append((key, vector))
