# ABOUTME: Tests for CoWork 3P custom gateway MDM generation (raw cowork_mdm_keys)
# ABOUTME: Verifies build_raw_mdm_config, format output, and legacy migration

"""Tests for CoWork 3P gateway provider.

A gateway profile is a raw bag of MDM keys (Profile.cowork_mdm_keys), 1:1 with
the .mobileconfig payload. build_raw_mdm_config emits them verbatim under
inferenceProvider=gateway; the format generators stringify/JSON-encode values.
Also covers migration of legacy typed gateway_* profiles into cowork_mdm_keys,
and asserts the Bedrock path is unchanged.
"""

import json
import plistlib

from claude_code_with_bedrock.cli.utils.cowork_3p import (
    add_websearch_mcp_config,
    build_mdm_config,
    build_raw_mdm_config,
    generate_mobileconfig,
    generate_reg_file,
)
from claude_code_with_bedrock.config import Profile


def _mdm_keys() -> dict:
    """Representative gateway MDM keys (native types), matching the reference."""
    return {
        "inferenceGatewayBaseUrl": "https://litellm.ai.apro.is/",
        "inferenceCredentialKind": "interactive",
        "inferenceGatewayOidc": {
            "issuer": "https://cognito-idp.eu-central-1.amazonaws.com/eu-central-1_dOkmg6m9I",
            "clientId": "6egm7l7ml71aiq9uqevn5frsa1",
            "scopes": "openid profile email",
            "redirectPort": 53280,
            "bearerTokenType": "id_token",
        },
        "inferenceCustomHeaders": {"X-Github-Repo": "claude-3p "},
        "inferenceModels": [
            {"name": "claude-opus-4-8", "labelOverride": "Claude Opus 4.8", "supports1m": True},
            {"name": "claude-haiku-4-5-20251001", "labelOverride": "Claude Haiku"},
        ],
        "managedMcpServers": [{"name": "Github", "transport": "http", "url": "https://gw/mcp"}],
        "banner": {"enabled": True, "text": "Claude Apró", "backgroundColor": "#914bf1", "textColor": "#FFFFFF"},
        "coworkEgressAllowedHosts": ["*"],
        "disableEssentialTelemetry": True,
    }


class TestBuildRawMdmConfig:
    def test_sets_gateway_provider_and_passes_keys_verbatim(self):
        c = build_raw_mdm_config(_mdm_keys())
        assert c["inferenceProvider"] == "gateway"
        assert c["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
        # native types preserved (generators stringify later)
        assert c["inferenceGatewayOidc"]["redirectPort"] == 53280
        assert c["inferenceModels"][0]["supports1m"] is True
        assert c["coworkEgressAllowedHosts"] == ["*"]
        # no Bedrock keys leak
        assert "inferenceBedrockRegion" not in c
        assert "inferenceCredentialHelper" not in c

    def test_empty_keys_still_sets_provider(self):
        assert build_raw_mdm_config({}) == {"inferenceProvider": "gateway"}
        assert build_raw_mdm_config(None) == {"inferenceProvider": "gateway"}

    def test_provider_overridable_by_dict(self):
        # A raw profile may target a non-gateway provider explicitly.
        c = build_raw_mdm_config({"inferenceProvider": "anthropic"})
        assert c["inferenceProvider"] == "anthropic"


class TestGatewayFormatGeneration:
    def test_mobileconfig_stringifies_all_keys(self, tmp_path):
        c = build_raw_mdm_config(_mdm_keys())
        payload = plistlib.loads(generate_mobileconfig(tmp_path, c).read_bytes())["PayloadContent"][0]
        assert payload["PayloadType"] == "com.anthropic.claudefordesktop"
        assert payload["inferenceProvider"] == "gateway"
        assert payload["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
        # complex values become JSON strings; bools become "true"/"false"
        assert json.loads(payload["inferenceGatewayOidc"])["redirectPort"] == 53280
        assert json.loads(payload["coworkEgressAllowedHosts"]) == ["*"]
        assert payload["disableEssentialTelemetry"] == "true"

    def test_mobileconfig_uses_raw_quotes_not_entities(self, tmp_path):
        """<string> JSON values use raw " (not &quot;), matching hand-authored plists.

        Quotes need no escaping in XML element text; & < > still must be escaped.
        """
        c = build_raw_mdm_config({"coworkEgressAllowedHosts": ["*"], "banner": {"text": "A & B <x>"}})
        raw = generate_mobileconfig(tmp_path, c).read_text(encoding="utf-8")
        assert "&quot;" not in raw
        assert '<string>["*"]</string>' in raw
        # critical XML chars still escaped, and it round-trips
        assert "&amp;" in raw and "&lt;" in raw
        payload = plistlib.loads(generate_mobileconfig(tmp_path, c).read_bytes())["PayloadContent"][0]
        assert json.loads(payload["banner"])["text"] == "A & B <x>"

    def test_reg_file_carries_gateway_keys(self, tmp_path):
        c = build_raw_mdm_config(_mdm_keys())
        text = generate_reg_file(tmp_path, c).read_text(encoding="utf-8")
        assert r"HKEY_CURRENT_USER\SOFTWARE\Policies\Claude" in text
        assert '"inferenceProvider"="gateway"' in text
        assert "coworkEgressAllowedHosts" in text


class TestGatewayWebsearchMerge:
    def test_admin_mcp_servers_merge_with_websearch_injection(self):
        c = build_raw_mdm_config(_mdm_keys())
        profile = Profile.from_dict(
            {
                "name": "gw",
                "provider_domain": "d",
                "client_id": "c",
                "credential_storage": "keyring",
                "aws_region": "eu-central-1",
                "identity_pool_name": "p",
                "web_search_enabled": True,
                "websearch_gateway_url": "https://ws.gateway.example.com/mcp",
                "auth_type": "oidc",
            }
        )

        class _NullConsole:
            def print(self, *a, **k):
                pass

        add_websearch_mcp_config(c, profile, _NullConsole())
        names = {s["name"] for s in json.loads(c["managedMcpServers"])}
        assert "Github" in names  # admin entry preserved (native list accepted)
        assert any(n != "Github" for n in names)  # websearch entry added


class TestLegacyGatewayMigration:
    """Old typed gateway_* profiles must fold into cowork_mdm_keys on load."""

    def test_gateway_fields_migrate_into_mdm_keys(self):
        p = Profile.from_dict(
            {
                "name": "gw",
                "provider_domain": "d",
                "client_id": "c",
                "credential_storage": "keyring",
                "aws_region": "eu-central-1",
                "identity_pool_name": "p",
                "cowork_inference_provider": "gateway",
                "gateway_base_url": "https://litellm.ai.apro.is/",
                "gateway_oidc_issuer": "https://issuer",
                "gateway_oidc_client_id": "abc",
                "gateway_oidc_redirect_port": 53280,
                "gateway_models": [{"name": "claude-opus-4-8", "supports1m": True}],
                "gateway_banner": {"enabled": True, "text": "Claude"},
                # legacy extra_keys stored complex values as JSON strings
                "cowork_3p_extra_keys": {"coworkEgressAllowedHosts": '["*"]'},
            }
        )
        m = p.cowork_mdm_keys
        assert m["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
        assert m["inferenceGatewayOidc"]["redirectPort"] == 53280
        assert m["inferenceGatewayOidc"]["bearerTokenType"] == "id_token"
        assert m["inferenceModels"][0]["supports1m"] is True
        assert m["banner"]["text"] == "Claude"
        assert m["disableDeploymentModeChooser"] is False
        # JSON-string extra_key decoded back to native (no double-encoding)
        assert m["coworkEgressAllowedHosts"] == ["*"]

    def test_no_migration_when_mdm_keys_already_present(self):
        p = Profile.from_dict(
            {
                "name": "gw",
                "provider_domain": "d",
                "client_id": "c",
                "credential_storage": "keyring",
                "aws_region": "eu-central-1",
                "identity_pool_name": "p",
                "gateway_base_url": "https://legacy/",
                "cowork_mdm_keys": {"inferenceGatewayBaseUrl": "https://new/"},
            }
        )
        # existing cowork_mdm_keys wins; legacy is not folded over it
        assert p.cowork_mdm_keys["inferenceGatewayBaseUrl"] == "https://new/"


class TestBedrockUnchanged:
    def test_bedrock_output_still_bedrock(self):
        c = build_mdm_config(bedrock_region="us-east-1", model_aliases=["opus", "sonnet", "haiku"])
        assert c["inferenceProvider"] == "bedrock"
        assert c["inferenceBedrockRegion"] == "us-east-1"
        assert "inferenceGatewayBaseUrl" not in c
