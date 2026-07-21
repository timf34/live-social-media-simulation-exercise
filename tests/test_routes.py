import json


def test_feed_page(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"LIVE SIMULATION" in res.data
    assert b"Signal" in res.data


def test_control_page(client):
    res = client.get("/control")
    assert res.status_code == 200
    assert b"Control Room" in res.data
    assert b"MeridianAI" in res.data  # account picker populated


def test_api_posts_returns_seeded_content(client):
    res = client.get("/api/posts?limit=200")
    assert res.status_code == 200
    posts = res.get_json()["posts"]
    assert len(posts) >= 30
    usernames = {p["account_username"] for p in posts}
    assert "MeridianAI" in usernames
    quoted = [p for p in posts if p.get("quoted_post")]
    replies = [p for p in posts if p.get("reply_to")]
    assert quoted and replies
    assert all(p["account"] is not None for p in posts)


def test_api_posts_since_filter(client):
    all_posts = client.get("/api/posts?limit=200").get_json()["posts"]
    mid_id = sorted(p["id"] for p in all_posts)[len(all_posts) // 2]
    newer = client.get(f"/api/posts?since={mid_id}").get_json()["posts"]
    assert newer
    assert all(p["id"] > mid_id for p in newer)


def test_state_endpoint(client):
    res = client.get("/api/state")
    data = res.get_json()
    assert data["mock_llm"] is True
    assert data["trending_topics"]
    assert "Meridian" in data["scenario_summary"]


def test_generate_edit_publish_flow(client):
    res = client.post("/api/generate", json={"title": "Rival lab announces surprise launch", "count": 4})
    assert res.status_code == 200
    drafts = res.get_json()["drafts"]
    assert len(drafts) == 4

    # edit one draft
    d0 = drafts[0]
    res = client.patch(f"/api/drafts/{d0['id']}", json={"text": "Edited text."})
    assert res.status_code == 200
    assert res.get_json()["draft"]["text"] == "Edited text."

    # delete another
    res = client.delete(f"/api/drafts/{drafts[1]['id']}")
    assert res.status_code == 200

    # publish immediately
    res = client.post("/api/publish", json={"window_seconds": 0})
    assert res.status_code == 200
    assert res.get_json()["count"] == 3
    published = client.get("/api/posts?limit=10").get_json()["posts"]
    assert any(p["text"] == "Edited text." for p in published)


def test_generate_requires_title(client):
    res = client.post("/api/generate", json={"title": ""})
    assert res.status_code == 400


def test_manual_post(client):
    res = client.post("/api/manual_post", json={"username": "ml_leaks", "text": "Manual test post."})
    assert res.status_code == 200
    res = client.post("/api/manual_post", json={"username": "nobody_here", "text": "x"})
    assert res.status_code == 400


def test_pause_resume(client):
    assert client.post("/api/pause").get_json()["is_paused"] is True
    assert client.get("/api/state").get_json()["is_paused"] is True
    assert client.post("/api/resume").get_json()["is_paused"] is False


def test_trending_update(client):
    res = client.post("/api/trending", json={"topics": [{"topic": "#Test", "posts": "1K"}]})
    assert res.status_code == 200
    assert client.get("/api/state").get_json()["trending_topics"][0]["topic"] == "#Test"
    assert client.post("/api/trending", json={"topics": "nope"}).status_code == 400
