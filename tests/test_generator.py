import pytest

from generator import GenerationError, MockGenerator, validate_batch
from models import Account, Event


def make_accounts():
    return {
        "alice": Account(username="alice", display_name="Alice"),
        "bob": Account(username="bob", display_name="Bob"),
    }


def test_validate_accepts_good_batch():
    posts, trending = validate_batch(
        {
            "posts": [
                {"username": "alice", "text": "First!", "post_type": "original", "delay_seconds": 0},
                {"username": "bob", "text": "Replying", "post_type": "reply", "reply_to_index": 0, "delay_seconds": 10},
                {"username": "alice", "text": "Quoting old", "post_type": "quote", "quote_post_id": 7, "delay_seconds": 20},
            ],
            "trending_topics": [{"topic": "#Hot", "posts": "9K"}],
        },
        make_accounts(),
        {7},
    )
    assert len(posts) == 3
    assert posts[1]["reply_to_index"] == 0
    assert posts[2]["quote_post_id"] == 7
    assert trending == [{"topic": "#Hot", "posts": "9K"}]


def test_validate_rejects_unknown_account():
    with pytest.raises(GenerationError, match="unknown account"):
        validate_batch({"posts": [{"username": "mallory", "text": "hi"}]}, make_accounts(), set())


def test_validate_rejects_bad_reply_index():
    with pytest.raises(GenerationError, match="reply_to_index"):
        validate_batch(
            {"posts": [{"username": "alice", "text": "hi", "post_type": "reply", "reply_to_index": 5}]},
            make_accounts(), set(),
        )


def test_validate_rejects_forward_reference():
    with pytest.raises(GenerationError):
        validate_batch(
            {"posts": [
                {"username": "alice", "text": "a", "post_type": "reply", "reply_to_index": 0},
            ]},
            make_accounts(), set(),
        )


def test_validate_rejects_unknown_post_id():
    with pytest.raises(GenerationError, match="unknown post id"):
        validate_batch(
            {"posts": [{"username": "alice", "text": "a", "post_type": "quote", "quote_post_id": 999}]},
            make_accounts(), set(),
        )


def test_validate_rejects_empty_text_and_bad_type():
    with pytest.raises(GenerationError, match="empty text"):
        validate_batch({"posts": [{"username": "alice", "text": "  "}]}, make_accounts(), set())
    with pytest.raises(GenerationError, match="post_type"):
        validate_batch({"posts": [{"username": "alice", "text": "x", "post_type": "scream"}]}, make_accounts(), set())


def test_validate_rejects_non_object():
    with pytest.raises(GenerationError):
        validate_batch(["not", "a", "dict"], make_accounts(), set())
    with pytest.raises(GenerationError):
        validate_batch({"posts": []}, make_accounts(), set())


def test_mock_generator_output_is_valid():
    accounts = list(make_accounts().values())
    event = Event(title="Something happened", description="desc", intensity=5, status="public")
    result = MockGenerator().generate_posts(event, "", [], accounts, 8, 5)
    assert len(result["posts"]) == 8
    assert result["trending_topics"]
    for p in result["posts"]:
        assert p["username"] in ("alice", "bob")
        assert p["text"]
    # replies reference earlier posts only
    for i, p in enumerate(result["posts"]):
        for key in ("reply_to_index", "quote_index"):
            if p[key] is not None:
                assert p[key] < i
