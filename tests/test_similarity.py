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
