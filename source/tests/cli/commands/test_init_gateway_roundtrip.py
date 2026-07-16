# ABOUTME: Regression test ensuring re-running init preserves gateway MDM keys
# ABOUTME: Guards _check_existing_deployment cowork_mdm_keys round-trip + migration

"""Regression test: re-running `ccwb init` must preserve the gateway config.

Gateway config is a single cowork_mdm_keys dict. `_check_existing_deployment`
must round-trip it verbatim, and a legacy typed gateway_* profile must migrate
into it on load. Mirrors the pattern in test_init_quota_roundtrip.py.
"""

import sys
from pathlib import Path
from unittest.mock import patch

# ruff: noqa: E402
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent))

from claude_code_with_bedrock.cli.commands.init import InitCommand
from claude_code_with_bedrock.config import Config, Profile

_MDM_KEYS = {
    "inferenceGatewayBaseUrl": "https://litellm.ai.apro.is/",
    "inferenceGatewayOidc": {"issuer": "https://issuer", "clientId": "abc", "redirectPort": 53280},
    "inferenceModels": [{"name": "claude-opus-4-8", "supports1m": True}],
    "coworkEgressAllowedHosts": ["*"],
    "banner": {"enabled": True, "text": "Claude Apró", "backgroundColor": "#914bf1"},
}


def _rebuild_config(profile: Profile) -> dict:
    command = InitCommand()
    fake_config = Config()
    with (
        patch.object(Config, "load", return_value=fake_config),
        patch.object(fake_config, "get_profile", return_value=profile),
        patch.object(InitCommand, "_stack_exists", side_effect=Exception("no creds")),
    ):
        return command._check_existing_deployment("test")


def _gateway_profile() -> Profile:
    return Profile(
        name="test",
        provider_domain="example.okta.com",
        client_id="0oa1",
        identity_pool_name="claude-code-auth",
        credential_storage="keyring",
        aws_region="eu-central-1",
        cowork_inference_provider="gateway",
        cowork_mdm_keys=dict(_MDM_KEYS),
    )


def test_rerun_preserves_provider_and_mdm_keys():
    rebuilt = _rebuild_config(_gateway_profile())
    assert rebuilt["cowork_3p"]["inference_provider"] == "gateway"
    m = rebuilt["cowork_mdm_keys"]
    assert m["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
    assert m["inferenceGatewayOidc"]["redirectPort"] == 53280
    assert m["inferenceModels"][0]["supports1m"] is True
    assert m["coworkEgressAllowedHosts"] == ["*"]
    assert m["banner"]["backgroundColor"] == "#914bf1"


def test_bedrock_profile_has_no_mdm_keys_block():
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
    assert "cowork_mdm_keys" not in rebuilt


def test_legacy_gateway_profile_survives_full_roundtrip():
    """Legacy gateway_* profile migrates, then round-trips as cowork_mdm_keys."""
    legacy = Profile.from_dict(
        {
            "name": "test",
            "provider_domain": "example.okta.com",
            "client_id": "0oa1",
            "credential_storage": "keyring",
            "aws_region": "eu-central-1",
            "identity_pool_name": "claude-code-auth",
            "cowork_inference_provider": "gateway",
            "gateway_base_url": "https://litellm.ai.apro.is/",
            "gateway_oidc_issuer": "https://issuer",
            "gateway_oidc_client_id": "abc",
        }
    )
    rebuilt = _rebuild_config(legacy)
    assert rebuilt["cowork_mdm_keys"]["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
