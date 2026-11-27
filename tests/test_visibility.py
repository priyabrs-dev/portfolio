import pytest

from tests.conftest import PASSWORD

DASH_CALLBACK = "/tools/{slug}/_dash-update-component"


def growth_callback_payload():
    """A real Dash callback request for the growth tool."""
    ids = ["growth-principal", "growth-monthly", "growth-rate", "growth-years"]
    values = [10_000, 500, 7, 10]
    inputs = [
        {"id": i, "property": "value", "value": v} for i, v in zip(ids, values, strict=True)
    ]
    return {
        "output": "..growth-chart.figure...growth-summary.children..",
        "outputs": [
            {"id": "growth-chart", "property": "figure"},
            {"id": "growth-summary", "property": "children"},
        ],
        "inputs": inputs,
        "changedPropIds": ["growth-years.value"],
        "state": [],
    }


def test_public_dash_tool_is_open_to_anyone(client):
    assert client.get("/tools/growth/").status_code == 200
    assert client.get("/tools/growth/_dash-layout").status_code == 200
    resp = client.post(DASH_CALLBACK.format(slug="growth"), json=growth_callback_payload())
    assert resp.status_code == 200
    assert "growth-chart" in resp.get_data(as_text=True)


def test_dash_page_uses_site_shell(client):
    html = client.get("/tools/growth/").get_data(as_text=True)
    assert "dist/output.css" in html
    assert "All tools" in html
    assert "Public Growth" in html


def test_private_page_redirects_anonymous_to_login(client):
    resp = client.get("/tools/secret-growth/")
    assert resp.status_code == 302
    assert "/login?next=/tools/secret-growth/" in resp.headers["Location"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/tools/secret-growth/_dash-layout"),
        ("get", "/tools/secret-growth/_dash-dependencies"),
        ("post", "/tools/secret-growth/_dash-update-component"),
    ],
)
def test_private_dash_endpoints_return_401(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_owner_can_use_private_tool(owner_client):
    assert owner_client.get("/tools/secret-growth/").status_code == 200
    resp = owner_client.post(
        DASH_CALLBACK.format(slug="secret-growth"), json=growth_callback_payload()
    )
    assert resp.status_code == 200


def test_unlisted_tool_is_usable_but_noindexed(client):
    resp = client.get("/tools/shared-growth/")
    assert resp.status_code == 200
    assert resp.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert "X-Robots-Tag" not in client.get("/tools/growth/").headers


def test_wrong_password_is_rejected(client):
    resp = client.post("/login", data={"password": "nope"})
    assert resp.status_code == 200
    assert "Incorrect password" in resp.get_data(as_text=True)
    assert client.get("/tools/secret-growth/").status_code == 302


def test_login_redirect_blocks_open_redirect(client):
    resp = client.post("/login?next=//evil.example", data={"password": PASSWORD})
    assert resp.headers["Location"] == "/"


def test_login_redirects_to_next(client):
    resp = client.post("/login?next=/tools/secret-growth/", data={"password": PASSWORD})
    assert resp.headers["Location"] == "/tools/secret-growth/"


def test_logout_clears_session(owner_client):
    owner_client.post("/logout")
    assert owner_client.get("/tools/secret-growth/").status_code == 302


def test_forward_auth_verify(client, owner_client):
    assert client.application.test_client().get("/auth/verify").status_code == 401
    assert owner_client.get("/auth/verify").status_code == 200


def test_dash_callbacks_are_rate_limited(make_app):
    client = make_app(RATELIMIT_ENABLED=True, DASH_CALLBACK_RATE="2/minute").test_client()
    url = DASH_CALLBACK.format(slug="growth")
    codes = [client.post(url, json=growth_callback_payload()).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    # Pages are not limited by the callback limit.
    assert client.get("/tools").status_code == 200


def test_login_is_rate_limited(make_app):
    client = make_app(RATELIMIT_ENABLED=True, LOGIN_RATE="2/minute").test_client()
    codes = [client.post("/login", data={"password": "x"}).status_code for _ in range(3)]
    assert codes[-1] == 429
