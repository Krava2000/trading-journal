"""Tests for journal search and tag extraction."""


def test_tags_extracted_on_save(client, auth_headers):
    resp = client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>Today I learned about #psychology and #risk_management</p>",
        "mood": 4,
    }, headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "psychology" in data["tags"]
    assert "risk_management" in data["tags"]


def test_tags_empty_when_no_hashtags(client, auth_headers):
    resp = client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>Normal entry without tags</p>",
        "mood": 3,
    }, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["tags"] == []


def test_tags_deduped_and_lowercased(client, auth_headers):
    resp = client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>#Education and #education again</p>",
        "mood": 4,
    }, headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["tags"] == ["education"]


def test_tags_returned_in_list(client, auth_headers):
    client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>#trading entry</p>",
    }, headers=auth_headers)

    resp = client.get("/api/journal/?month=2026-04", headers=auth_headers)
    assert resp.status_code == 200
    notes = resp.json()
    assert len(notes) == 1
    assert "trading" in notes[0]["tags"]


def test_tags_returned_in_get(client, auth_headers):
    client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>#setup_review today</p>",
    }, headers=auth_headers)

    resp = client.get("/api/journal/2026-04-19", headers=auth_headers)
    assert resp.status_code == 200
    assert "setup_review" in resp.json()["tags"]


def test_cyrillic_tags(client, auth_headers):
    resp = client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>Записал #обучение и #психология</p>",
    }, headers=auth_headers)
    assert resp.status_code == 200
    assert "обучение" in resp.json()["tags"]
    assert "психология" in resp.json()["tags"]


# ── Search ────────────────────────────────────────────────────────────────────

def test_search_by_text(client, auth_headers):
    client.put("/api/journal/2026-04-18", json={
        "date": "2026-04-18",
        "content": "<p>Studied candlestick patterns today</p>",
    }, headers=auth_headers)
    client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>Worked on risk management</p>",
    }, headers=auth_headers)

    resp = client.get("/api/journal/search?q=candlestick", headers=auth_headers)
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 1
    assert results[0]["date"] == "2026-04-18"
    assert "candlestick" in results[0]["preview"].lower()


def test_search_by_tag(client, auth_headers):
    client.put("/api/journal/2026-04-18", json={
        "date": "2026-04-18",
        "content": "<p>Great session #education #psychology</p>",
    }, headers=auth_headers)

    resp = client.get("/api/journal/search?q=%23education", headers=auth_headers)
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 1
    assert "education" in results[0]["tags"]


def test_search_by_tag_returns_all_matches_not_capped(client, auth_headers):
    """Hashtag search must return EVERY note carrying the tag, not a recent-N
    slice — a heavy journal with >50 notes sharing a tag previously returned all."""
    for i in range(60):
        # Distinct dates (one note per date): months 1-3, days 1-20.
        date = f"2026-{(i // 20) + 1:02d}-{(i % 20) + 1:02d}"
        client.put(f"/api/journal/{date}", json={
            "date": date,
            "content": "<p>#setup entry</p>",
        }, headers=auth_headers)
    resp = client.get("/api/journal/search?q=%23setup", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 60


def test_search_by_tag_underscore_not_wildcard(client, auth_headers):
    """An underscore in the tag must be a literal, not a LIKE single-char wildcard:
    searching #test_value must not return a note tagged only #testavalue."""
    client.put("/api/journal/2026-05-01", json={
        "date": "2026-05-01", "content": "<p>#testavalue note</p>",
    }, headers=auth_headers)
    resp = client.get("/api/journal/search?q=%23test_value", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == []


def test_search_no_results(client, auth_headers):
    resp = client.get("/api/journal/search?q=nonexistentterm", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json() == []


def test_search_case_insensitive(client, auth_headers):
    client.put("/api/journal/2026-04-18", json={
        "date": "2026-04-18",
        "content": "<p>FIBONACCI retracement analysis</p>",
    }, headers=auth_headers)

    resp = client.get("/api/journal/search?q=fibonacci", headers=auth_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1


def test_tags_update_on_content_change(client, auth_headers):
    """Tags should update when content changes."""
    client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>#old_tag content</p>",
    }, headers=auth_headers)

    resp = client.put("/api/journal/2026-04-19", json={
        "date": "2026-04-19",
        "content": "<p>#new_tag updated content</p>",
    }, headers=auth_headers)
    assert resp.status_code == 200
    tags = resp.json()["tags"]
    assert "new_tag" in tags
    assert "old_tag" not in tags
