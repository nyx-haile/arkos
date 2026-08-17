"""Tests for ConfigLoader in config_module/loader.py."""

import re
from pathlib import Path

import pytest
import yaml

from config_module.loader import ConfigLoader

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_CONFIG = REPO_ROOT / "config_module" / "config.yaml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# ${VAR} interpolations, as recognised by ConfigLoader._substitute_env_vars.
ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# `KEY=value` declarations in a dotenv file, optionally `export`-prefixed.
ENV_DECL_PATTERN = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def _parse_env_example() -> dict[str, str]:
    """Parse .env.example into {name: value}, skipping comments and blank lines."""
    parsed = {}
    for line in ENV_EXAMPLE.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = ENV_DECL_PATTERN.match(line)
        if match:
            parsed[match.group(1)] = match.group(2).strip()
    return parsed


@pytest.fixture
def simple_config(tmp_path):
    """Create a simple YAML config file."""
    config_data = {
        "app": {"port": 8080, "host": "localhost", "debug": True},
        "llm": {"base_url": "http://localhost:30000/v1", "max_tokens": 1024},
        "database": {"name": "testdb"},
    }
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.dump(config_data))
    return str(config_file)


@pytest.fixture
def env_var_config(tmp_path):
    """Create a config file with environment variable references."""
    config_data = {
        "database": {"url": "${DB_URL}", "password": "${DB_PASS}"},
        "app": {"name": "arkos"},
    }
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.dump(config_data))
    return str(config_file)


@pytest.fixture
def nested_config(tmp_path):
    """Create a deeply nested config."""
    config_data = {
        "level1": {
            "level2": {
                "level3": {"value": "deep"},
            }
        }
    }
    config_file = tmp_path / "config.yaml"
    config_file.write_text(yaml.dump(config_data))
    return str(config_file)


class TestConfigLoaderInit:
    def test_init_with_valid_path(self, simple_config):
        loader = ConfigLoader(simple_config)
        assert loader.config_path == Path(simple_config)

    def test_init_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            ConfigLoader(str(tmp_path / "nonexistent.yaml"))

    def test_config_starts_unloaded(self, simple_config):
        loader = ConfigLoader(simple_config)
        assert loader._config is None


class TestConfigLoaderLoad:
    def test_load_returns_dict(self, simple_config):
        loader = ConfigLoader(simple_config)
        config = loader.load()
        assert isinstance(config, dict)

    def test_load_correct_values(self, simple_config):
        loader = ConfigLoader(simple_config)
        config = loader.load()
        assert config["app"]["port"] == 8080
        assert config["llm"]["base_url"] == "http://localhost:30000/v1"

    def test_load_caches_result(self, simple_config):
        loader = ConfigLoader(simple_config)
        first = loader.load()
        second = loader.load()
        assert first is second  # Same object reference = cached


class TestConfigLoaderGet:
    def test_get_top_level(self, simple_config):
        loader = ConfigLoader(simple_config)
        app = loader.get("app")
        assert isinstance(app, dict)
        assert app["port"] == 8080

    def test_get_nested_dot_notation(self, simple_config):
        loader = ConfigLoader(simple_config)
        assert loader.get("app.port") == 8080
        assert loader.get("llm.base_url") == "http://localhost:30000/v1"

    def test_get_missing_key_returns_default(self, simple_config):
        loader = ConfigLoader(simple_config)
        assert loader.get("nonexistent") is None
        assert loader.get("nonexistent", default=42) == 42

    def test_get_missing_nested_key_returns_default(self, simple_config):
        loader = ConfigLoader(simple_config)
        assert loader.get("app.nonexistent") is None
        assert loader.get("app.nonexistent", default="fallback") == "fallback"

    def test_get_deeply_nested(self, nested_config):
        loader = ConfigLoader(nested_config)
        assert loader.get("level1.level2.level3.value") == "deep"

    def test_get_partially_missing_path(self, nested_config):
        loader = ConfigLoader(nested_config)
        assert loader.get("level1.level2.missing.value") is None


class TestConfigLoaderEnvSubstitution:
    def test_env_var_substitution(self, env_var_config, monkeypatch):
        monkeypatch.setenv("DB_URL", "postgresql://localhost/test")
        monkeypatch.setenv("DB_PASS", "secret123")
        loader = ConfigLoader(env_var_config)
        config = loader.load()
        assert config["database"]["url"] == "postgresql://localhost/test"
        assert config["database"]["password"] == "secret123"

    def test_missing_env_var_raises(self, env_var_config, monkeypatch):
        monkeypatch.delenv("DB_URL", raising=False)
        monkeypatch.delenv("DB_PASS", raising=False)
        loader = ConfigLoader(env_var_config)
        with pytest.raises(EnvironmentError, match="Environment variable"):
            loader.load()

    def test_non_env_strings_unchanged(self, simple_config):
        loader = ConfigLoader(simple_config)
        config = loader.load()
        assert config["app"]["host"] == "localhost"

    def test_env_var_in_list(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ITEM_VAL", "resolved")
        config_data = {"items": ["${ITEM_VAL}", "static"]}
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.dump(config_data))
        loader = ConfigLoader(str(config_file))
        config = loader.load()
        assert config["items"] == ["resolved", "static"]


class TestConfigLoaderReload:
    def test_reload_clears_cache(self, tmp_path):
        config_data = {"version": 1}
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.dump(config_data))
        loader = ConfigLoader(str(config_file))

        assert loader.load()["version"] == 1

        # Update file
        config_file.write_text(yaml.dump({"version": 2}))
        reloaded = loader.reload()
        assert reloaded["version"] == 2

    def test_reload_returns_new_dict(self, simple_config):
        loader = ConfigLoader(simple_config)
        first = loader.load()
        reloaded = loader.reload()
        assert first is not reloaded  # Different objects after reload


class TestEnvExampleCoversConfig:
    """The README tells you to `cp .env.example .env`; that must be enough to boot.

    Every ${VAR} in config.yaml is mandatory — ConfigLoader raises OSError on the
    first unset one — so an undeclared var makes the documented setup fail.
    """

    def test_every_config_var_is_declared_in_env_example(self):
        referenced = set(ENV_VAR_PATTERN.findall(REAL_CONFIG.read_text()))
        assert referenced, "expected config.yaml to interpolate at least one ${VAR}"

        missing = sorted(referenced - set(_parse_env_example()))
        assert not missing, f".env.example does not declare: {missing}"

    def test_real_config_loads_with_only_env_example(self, monkeypatch):
        """End-to-end: a clean env plus .env.example alone must load config.yaml."""
        for name in ENV_VAR_PATTERN.findall(REAL_CONFIG.read_text()):
            monkeypatch.delenv(name, raising=False)
        for name, value in _parse_env_example().items():
            monkeypatch.setenv(name, value)

        ConfigLoader(str(REAL_CONFIG)).load()
