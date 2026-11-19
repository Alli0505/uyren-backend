"""Every container of the prod Compose stack must load its settings from env.prod.example-shaped values."""

import os
import re
from pathlib import Path

import pytest
import yaml

from app.core.config import DatabaseOnlySettings, Settings

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
APP_IMAGE = "uyren-backend:"
# What an operator must fill in (blank in the example): distinct real-looking secrets.
FILLED = {"POSTGRES_PASSWORD": "pg-password", "UYREN_JWT_SECRET": "j" * 40, "UYREN_OTP_PEPPER": "p" * 40}
VARIABLE = re.compile(r"\$\{([A-Z_]+)(?::[?-][^}]*)?\}")


def example_values() -> dict[str, str]:
    values = {}
    for line in (DEPLOY / "env.prod.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key] = value
    return {**values, **{k: v for k, v in FILLED.items() if not values.get(k)}}


def app_services() -> dict[str, dict]:
    compose = yaml.safe_load((DEPLOY / "docker-compose.prod.yml").read_text())
    return {
        name: service
        for name, service in compose["services"].items()
        if str(service.get("image", "")).startswith(APP_IMAGE)
    }


def container_env(service: dict) -> dict[str, str]:
    env = example_values() if service.get("env_file") else {}
    for key, value in (service.get("environment") or {}).items():
        env[key] = VARIABLE.sub(lambda m: env.get(m.group(1), ""), str(value))
    return env


@pytest.fixture
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("UYREN_"):
            monkeypatch.delenv(key)
    return monkeypatch


@pytest.mark.parametrize("name", sorted(app_services()))
def test_each_app_container_loads_prod_settings(name, clean_env):
    for key, value in container_env(app_services()[name]).items():
        clean_env.setenv(key, value)

    settings = Settings(_env_file=None)

    assert settings.env == "prod" and settings.tilmate_published_only is True


def test_the_stack_has_the_three_app_containers():
    assert set(app_services()) == {"migrate", "api", "worker"}


def test_migrations_need_only_the_database_address(clean_env):
    clean_env.setenv("UYREN_DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/uyren")

    assert DatabaseOnlySettings(_env_file=None).database_url.endswith("@db:5432/uyren")
    assert "DatabaseOnlySettings" in (DEPLOY.parent / "migrations" / "env.py").read_text()
