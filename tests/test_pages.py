def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json == {"status": "ok"}


def test_index_renders_featured_public_tool(client):
    resp = client.get("/")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Public Growth" in html
    assert "Private Growth" not in html


def test_gallery_shows_only_public_tools_to_visitors(client):
    html = client.get("/tools").get_data(as_text=True)
    assert "Public Growth" in html
    assert "External Repo" in html
    assert "Private Growth" not in html
    assert "Unlisted Growth" not in html
    assert 'aria-current="page"' in html  # Tools nav link marked active


def test_gallery_shows_everything_to_owner(owner_client):
    html = owner_client.get("/tools").get_data(as_text=True)
    for title in ("Public Growth", "Private Growth", "Unlisted Growth", "External Repo"):
        assert title in html


def test_gallery_tag_filter_and_htmx_partial(client):
    resp = client.get("/tools?tag=Flask", headers={"HX-Request": "true"})
    html = resp.get_data(as_text=True)
    assert "<html" not in html
    assert "External Repo" in html
    assert "Public Growth" not in html
    assert "HX-Request" in resp.headers.get("Vary", "")


def test_htmx_history_restore_gets_full_page(client):
    resp = client.get(
        "/tools", headers={"HX-Request": "true", "HX-History-Restore-Request": "true"}
    )
    assert "<html" in resp.get_data(as_text=True)


def test_404_uses_branded_page(client):
    resp = client.get("/nope")
    assert resp.status_code == 404
    assert "Page not found" in resp.get_data(as_text=True)


def test_robots_does_not_leak_private_paths(client):
    body = client.get("/robots.txt").get_data(as_text=True)
    assert "secret-growth" not in body


def test_privacy_page_is_public_and_linked(client):
    resp = client.get("/privacy")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "gmail.readonly" in html
    assert "Limited Use" in html
    assert 'href="/privacy"' in client.get("/").get_data(as_text=True)
