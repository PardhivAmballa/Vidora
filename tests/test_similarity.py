from src.similarity import build_metadata_text, rank_by_metadata_similarity


def test_build_metadata_text_ignores_missing_fields():
    record = {
        "title": "Dynamic Programming Basics",
        "description": "Memoization and tabulation",
        "tags": ["dp", "algorithms"],
    }
    text = build_metadata_text(record)
    assert "Dynamic Programming Basics" in text
    assert "Memoization and tabulation" in text
    assert "dp algorithms" in text


def test_rank_by_metadata_similarity_orders_relevant_items_first():
    source = {
        "video_id": "src1",
        "title": "Python Asyncio Event Loop Explained",
        "description": "Coroutines, tasks, and non-blocking I/O in Python",
        "tags": ["python", "asyncio", "concurrency"],
    }
    candidates = [
        {
            "video_id": "c1",
            "title": "Baking Sourdough Bread at Home",
            "description": "Flour hydration and fermentation steps",
            "tags": ["baking", "bread"],
        },
        {
            "video_id": "c2",
            "title": "Python Asyncio Tasks and Coroutines",
            "description": "Practical guide to asyncio event loop and tasks in Python",
            "tags": ["python", "asyncio"],
        },
    ]
    ranked = rank_by_metadata_similarity(source, candidates, top_k=2)
    assert len(ranked) == 2
    assert ranked[0]["video_id"] == "c2"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["similarity_score"] >= ranked[1]["similarity_score"]


def test_rank_by_metadata_similarity_handles_empty_metadata():
    source = {"video_id": "src_empty"}
    candidates = [{"video_id": "c_empty"}]
    ranked = rank_by_metadata_similarity(source, candidates)
    assert len(ranked) == 1
    assert ranked[0]["similarity_score"] == 0.0
    assert ranked[0]["rank"] == 1


def _assert_unscored_in_original_order(ranked, expected_ids):
    assert [item["video_id"] for item in ranked] == expected_ids
    assert [item["rank"] for item in ranked] == list(range(1, len(expected_ids) + 1))
    for item in ranked:
        assert item["similarity_score"] == 0.0
        assert item["similarity_rationale"] == "Insufficient metadata text for TF-IDF comparison."


def test_rank_handles_stop_word_only_metadata_without_crashing():
    source = {"video_id": "src", "title": "Is It?", "description": "What is this"}
    candidates = [
        {"video_id": "c1", "title": "is it"},
        {"video_id": "c2", "title": "what is this", "tags": ["the", "and"]},
        {"video_id": "c3", "title": "Was it"},
    ]
    _assert_unscored_in_original_order(
        rank_by_metadata_similarity(source, candidates), ["c1", "c2", "c3"]
    )
    _assert_unscored_in_original_order(
        rank_by_metadata_similarity(source, candidates, top_k=2), ["c1", "c2"]
    )


def test_rank_handles_emoji_punctuation_and_single_letter_metadata():
    source = {"video_id": "src", "title": "\U0001f525\U0001f525 !!!"}
    candidates = [
        {"video_id": "c1", "title": "A"},
        {"video_id": "c2", "title": "?", "channel_title": "\u2728"},
    ]
    _assert_unscored_in_original_order(
        rank_by_metadata_similarity(source, candidates), ["c1", "c2"]
    )


def test_rank_with_stop_word_source_and_real_candidate_words_still_scores():
    source = {"video_id": "src", "title": "Is It?"}
    candidates = [{"video_id": "c1", "title": "Raft consensus"}]
    ranked = rank_by_metadata_similarity(source, candidates)
    assert len(ranked) == 1
    assert ranked[0]["similarity_score"] == 0.0
    assert ranked[0]["similarity_rationale"] == "Cosine similarity over TF-IDF metadata features."
    assert ranked[0]["rank"] == 1


def test_metadata_text_includes_category_name_from_id_or_name():
    """FR-1.4: title, description, tags and category name form one text."""
    text = build_metadata_text(
        {"title": "Raft", "description": "Consensus", "tags": ["paxos"], "category_id": "27"}
    )
    assert text == "Raft Consensus paxos Education"
    assert build_metadata_text({"title": "Raft", "category_name": "Science & Technology"}) == (
        "Raft Science & Technology"
    )
    # Missing or unknown categories add nothing and never fail.
    assert build_metadata_text({"title": "Raft", "category_id": ""}) == "Raft"
    assert build_metadata_text({"title": "Raft", "category_id": "999"}) == "Raft"


def test_shared_category_name_raises_similarity_when_other_text_is_equal():
    source = {"title": "lecture notes", "category_id": "27"}
    same_category = {"video_id": "a", "title": "lecture notes", "category_id": "27"}
    other_category = {"video_id": "b", "title": "lecture notes", "category_id": "10"}
    ranked = rank_by_metadata_similarity(source, [other_category, same_category])
    assert ranked[0]["video_id"] == "a"
    assert ranked[0]["similarity_score"] > ranked[1]["similarity_score"]
