import pytest

from hub import create_app
from hub.registry import RegistryError, load_registry
from hub.services.growth import LIMITS, project


def write(tmp_path, body):
    path = tmp_path / "tools.toml"
    path.write_text(body)
    return path


def test_rejects_unknown_visibility(tmp_path):
    path = write(tmp_path, '[[tool]]\nslug="a"\ntitle="A"\nvisibility="secret"\n')
    with pytest.raises(RegistryError, match="visibility"):
        load_registry(path)


def test_rejects_duplicate_slugs(tmp_path):
    path = write(tmp_path, '[[tool]]\nslug="a"\ntitle="A"\n[[tool]]\nslug="a"\ntitle="B"\n')
    with pytest.raises(RegistryError, match="Duplicate"):
        load_registry(path)


def test_external_tool_requires_url(tmp_path):
    path = write(tmp_path, '[[tool]]\nslug="a"\ntitle="A"\nkind="external"\n')
    with pytest.raises(RegistryError, match="url"):
        load_registry(path)


def test_shipped_registry_is_valid():
    registry = load_registry("tools.toml")
    assert registry.get("growth") is not None


def test_production_requires_secret_key(tools_file):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production", TOOLS_FILE=str(tools_file))


@pytest.mark.parametrize("secret", ["change-me", ""])
def test_production_rejects_placeholder_secret_key(tools_file, secret):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production", TOOLS_FILE=str(tools_file), SECRET_KEY=secret)


def test_growth_projection_math():
    p = project(1000, 0, 12, 1)
    assert p.years == [0, 1]
    assert p.final_balance == pytest.approx(1000 * (1 + 0.01) ** 12, abs=0.01)
    assert p.total_contributed == 1000


def test_growth_inputs_are_clamped():
    p = project(None, -5, 999, 10_000)
    assert len(p.years) == LIMITS["years"][1] + 1
    assert p.total_contributed == 0
