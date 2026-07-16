# ABOUTME: Regression test ensuring re-running init preserves saved gateway fields
# ABOUTME: Guards _check_existing_deployment gateway reconstruction against drift

"""Regression test: re-running `ccwb init` must preserve gateway provider settings.

`_check_existing_deployment` rebuilds the config dict from a saved Profile. It
must mirror every gateway field `_save_configuration` persists — otherwise a
re-run silently resets a gateway profile back toward bedrock defaults. Mirrors
the pattern in test_init_quota_roundtrip.py.
"""

import sys
from pathlib import Path
from unittest.mock import patch

# ruff: noqa: E402
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from claude_code_with_bedrock.cli.commands.init import InitCommand
from claude_code_with_bedrock.config import Config, Profile


def _make_gateway_profile() -> Profile:
    return Profile(
        name="test",
        provider_domain="example.okta.com",
        client_id="0oa1234567890",
        identity_pool_name="claude-code-auth",
        credential_storage="keyring",
        aws_region="eu-central-1",
        cowork_inference_provider="gateway",
        gateway_base_url="https://litellm.ai.apro.is/",
        gateway_oidc_issuer="https://cognito-idp.eu-central-1.amazonaws.com/eu-central-1_dOkmg6m9I",
        gateway_oidc_client_id="6egm7l7ml71aiq9uqevn5frsa1",
        gateway_oidc_redirect_port=53280,
        gateway_custom_headers={"X-Github-Repo": "claude-3p "},
        gateway_models=[{"name": "claude-opus-4-8", "labelOverride": "Claude Opus 4.8", "supports1m": True}],
        gateway_managed_mcp_servers=[{"name": "Github", "url": "https://gw/mcp"}],
        gateway_banner={"enabled": True, "text": "Claude Apró", "backgroundColor": "#000000", "textColor": "#FFFFFF"},
    )


def _rebuild_config(profile: Profile) -> dict:
    command = InitCommand()
    fake_config = Config()
    with (
        patch.object(Config, "load", return_value=fake_config),
        patch.object(fake_config, "get_profile", return_value=profile),
        patch.object(InitCommand, "_stack_exists", side_effect=Exception("no creds")),
    ):
        return command._check_existing_deployment("test")


def test_rerun_preserves_provider_and_gateway_block():
    rebuilt = _rebuild_config(_make_gateway_profile())

    assert rebuilt["cowork_3p"]["inference_provider"] == "gateway"
    gw = rebuilt["gateway"]
    assert gw["base_url"] == "https://litellm.ai.apro.is/"
    assert gw["oidc_issuer"].endswith("eu-central-1_dOkmg6m9I")
    assert gw["oidc_client_id"] == "6egm7l7ml71aiq9uqevn5frsa1"
    assert gw["oidc_redirect_port"] == 53280
    assert gw["custom_headers"] == {"X-Github-Repo": "claude-3p "}
    assert gw["models"][0]["supports1m"] is True
    assert gw["managed_mcp_servers"][0]["name"] == "Github"
    assert gw["banner"]["text"] == "Claude Apró"


def test_bedrock_profile_has_no_gateway_block():
    """A default (bedrock) profile must not grow a gateway section on re-run."""
    bedrock = Profile(
        name="test",
        provider_domain="example.okta.com",
        client_id="0oa1",
        identity_pool_name="claude-code-auth",
        credential_storage="keyring",
        aws_region="us-east-1",
    )
    rebuilt = _rebuild_config(bedrock)
    assert rebuilt["cowork_3p"]["inference_provider"] == "bedrock"
    assert "gateway" not in rebuilt
