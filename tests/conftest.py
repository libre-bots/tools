from __future__ import annotations

import pytest
from librebots.kit import Config

pytest_plugins = ["github_bot"]

ENVIRONMENT = {
    "DISCORD_TOKEN": "MTIzNDU2Nzg5MDEyMzQ1Njc4.GabcDE.fake-token-for-tests-only-0123456789",
    "HUB_ADDRESS": "127.0.0.1:1",
    "HUB_TOKEN": "tools-token",
    "HUB_TLS": "false",
    "OPERATOR_NAME": "Libre Bots",
    "OPERATOR_CONTACT": "contact@example.org",
    "PRIVACY_POLICY_URL": "https://example.org/privacy",
}


@pytest.fixture
def config() -> Config:
    return Config.from_env(ENVIRONMENT)
