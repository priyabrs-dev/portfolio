import pytest
from werkzeug.security import generate_password_hash

from hub import create_app

PASSWORD = "correct horse"

TOOLS_TOML = """
[[tool]]
slug = "growth"
title = "Public Growth"
kind = "dash"
visibility = "public"
tags = ["Dash"]
featured = true

[[tool]]
slug = "secret-growth"
title = "Private Growth"
kind = "dash"
module = "hub.dash_tools.growth"
visibility = "private"
tags = ["Private"]

[[tool]]
slug = "shared-growth"
title = "Unlisted Growth"
kind = "dash"
module = "hub.dash_tools.growth"
visibility = "unlisted"

[[tool]]
slug = "repo"
title = "External Repo"
kind = "external"
url = "https://example.com/repo"
tags = ["Flask"]
"""


@pytest.fixture
def tools_file(tmp_path):
    path = tmp_path / "tools.toml"
    path.write_text(TOOLS_TOML)
    return path


@pytest.fixture
def make_app(tools_file):
    def _make(**overrides):
        config = {
            "TOOLS_FILE": str(tools_file),
            "ADMIN_PASSWORD_HASH": generate_password_hash(PASSWORD, method="pbkdf2:sha256"),
        }
        config.update(overrides)
        return create_app("testing", **config)

    return _make


@pytest.fixture
def app(make_app):
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def owner_client(client):
    resp = client.post("/login", data={"password": PASSWORD})
    assert resp.status_code == 302
    return client
