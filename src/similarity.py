"""
Local Metadata Similarity Engine for Vidora.
Computes deterministic TF-IDF vectorization and cosine similarity over video/channel metadata.
"""

from typing import Any, Dict, List, Optional
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


def build_metadata_text(record: Dict[str, Any]) -> str:
    """
    Construct a deterministic text representation from available metadata fields.
    Does not use popularity metrics (views, likes, comments) or invent missing values.
    """
    parts: List[str] = []

    # Only text fields are used, so rankings reflect content rather than popularity.
    title = record.get("title")
    if isinstance(title, str) and title.strip():
        parts.append(title.strip())

    description = record.get("description")
    if isinstance(description, str) and description.strip():
        parts.append(description.strip())

    channel_title = record.get("channel_title")
    if isinstance(channel_title, str) and channel_title.strip():
        parts.append(channel_title.strip())

    # Tags are joined into one phrase so they add terms without changing the field order.
    tags = record.get("tags")
    if isinstance(tags, list):
        clean_tags = [str(t).strip() for t in tags if isinstance(t, str) and t.strip()]
        if clean_tags:
            parts.append(" ".join(clean_tags))

    return " ".join(parts).strip()


def _unscored(
    candidates: List[Dict[str, Any]],
    top_k: Optional[int],
) -> List[Dict[str, Any]]:
    """Return candidates in their original order with zero similarity."""
    ranked_empty = []
    for idx, item in enumerate(candidates):
        enriched = dict(item)
        enriched["similarity_score"] = 0.0
        enriched["similarity_rationale"] = "Insufficient metadata text for TF-IDF comparison."
        enriched["rank"] = idx + 1
        ranked_empty.append(enriched)
    return ranked_empty[:top_k] if top_k is not None else ranked_empty


def rank_by_metadata_similarity(
    source_item: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    top_k: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Rank candidate items against a source item using TF-IDF and cosine similarity.
    Returns a sorted list of candidate copies augmented with similarity_score and rationale.
    """
    if not candidates:
        return []

    # Source goes first (row 0) so every candidate is scored against the same fitted vocabulary.
    source_text = build_metadata_text(source_item)
    candidate_texts = [build_metadata_text(item) for item in candidates]

    # With no usable text there is nothing to compare, so keep the original order.
    if not source_text or not any(candidate_texts):
        return _unscored(candidates, top_k)

    corpus = [source_text] + candidate_texts
    vectorizer = TfidfVectorizer(lowercase=True, stop_words="english")
    try:
        tfidf_matrix = vectorizer.fit_transform(corpus)
    except ValueError:
        # No usable terms remain after stop-word removal (for example "Is it?" or emoji-only text).
        return _unscored(candidates, top_k)

    # Cosine similarity of the source row against each candidate row (rows 1..n).
    source_vec = tfidf_matrix.getrow(0)
    scores = [
        cosine_similarity(source_vec, tfidf_matrix.getrow(row_idx)).item()
        for row_idx in range(1, len(corpus))
    ]

    scored_items: List[Dict[str, Any]] = []
    for item, score in zip(candidates, scores):
        enriched = dict(item)
        bounded_score = round(float(max(0.0, min(1.0, score))), 6)
        enriched["similarity_score"] = bounded_score
        enriched["similarity_rationale"] = "Cosine similarity over TF-IDF metadata features."
        scored_items.append(enriched)

    # Highest similarity first; ties keep input order because the sort is stable.
    scored_items.sort(key=lambda entry: entry["similarity_score"], reverse=True)

    for rank_idx, entry in enumerate(scored_items, start=1):
        entry["rank"] = rank_idx

    if top_k is not None:
        return scored_items[: max(0, int(top_k))]
    return scored_items
