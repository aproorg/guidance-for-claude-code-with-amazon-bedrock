# ABOUTME: Tests for CoWork 3P custom gateway inference provider MDM generation
# ABOUTME: Verifies inferenceProvider=gateway keys, OIDC block, and format output

"""Tests for CoWork 3P gateway provider (inferenceProvider=gateway).

Covers build_gateway_mdm_config plus the format generators, and asserts the
Bedrock path is unchanged (backward-compat regression). Mirrors the hand-crafted
reference .mobileconfig shape (LiteLLM gateway + Cognito OIDC).
"""

import json
import plistlib

from claude_code_with_bedrock.cli.utils.cowork_3p import (
    add_websearch_mcp_config,
    build_gateway_mdm_config,
    build_mdm_config,
    generate_mobileconfig,
    generate_reg_file,
)
from claude_code_with_bedrock.config import Profile


def _gateway_config() -> dict:
    """A representative gateway config matching the reference profile."""
    return {
        "base_url": "https://litellm.ai.apro.is/",
        "credential_kind": "interactive",
        "oidc_issuer": "https://cognito-idp.eu-central-1.amazonaws.com/eu-central-1_dOkmg6m9I",
        "oidc_client_id": "6egm7l7ml71aiq9uqevn5frsa1",
        "oidc_scopes": "openid profile email",
        "oidc_redirect_port": 53280,
        "oidc_bearer_token_type": "id_token",
        "custom_headers": {"X-Github-Repo": "claude-3p "},
        "models": [
            {"name": "claude-opus-4-8", "labelOverride": "Claude Opus 4.8", "supports1m": True},
            {"name": "claude-haiku-4-5-20251001", "labelOverride": "Claude Haiku"},
        ],
        "managed_mcp_servers": [{"name": "Github", "transport": "http", "url": "https://gw/mcp"}],
        "banner": {"enabled": True, "text": "Claude Apró", "backgroundColor": "#000000", "textColor": "#FFFFFF"},
    }


class TestBuildGatewayMdmConfig:
    def test_sets_gateway_provider_and_base_url(self):
        c = build_gateway_mdm_config(_gateway_config())
        assert c["inferenceProvider"] == "gateway"
        assert c["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
        assert c["inferenceCredentialKind"] == "interactive"
        # Bedrock-only keys must NOT leak into a gateway config
        assert "inferenceBedrockRegion" not in c
        assert "inferenceCredentialHelper" not in c

    def test_oidc_block_is_json_with_expected_fields(self):
        c = build_gateway_mdm_config(_gateway_config())
        oidc = json.loads(c["inferenceGatewayOidc"])
        assert oidc["issuer"].endswith("eu-central-1_dOkmg6m9I")
        assert oidc["clientId"] == "6egm7l7ml71aiq9uqevn5frsa1"
        assert oidc["scopes"] == "openid profile email"
        assert oidc["redirectPort"] == 53280
        assert oidc["bearerTokenType"] == "id_token"

    def test_redirect_port_omitted_when_none(self):
        gc = _gateway_config()
        gc["oidc_redirect_port"] = None
        c = build_gateway_mdm_config(gc)
        assert "redirectPort" not in json.loads(c["inferenceGatewayOidc"])

    def test_oidc_omitted_without_issuer_or_client(self):
        gc = _gateway_config()
        gc["oidc_issuer"] = ""
        c = build_gateway_mdm_config(gc)
        assert "inferenceGatewayOidc" not in c

    def test_models_preserve_supports1m(self):
        c = build_gateway_mdm_config(_gateway_config())
        models = json.loads(c["inferenceModels"])
        assert models[0]["supports1m"] is True
        # Entry without supports1m stays absent (not coerced to False)
        assert "supports1m" not in models[1]

    def test_custom_headers_and_banner_are_json_strings(self):
        c = build_gateway_mdm_config(_gateway_config())
        assert json.loads(c["inferenceCustomHeaders"]) == {"X-Github-Repo": "claude-3p "}
        assert json.loads(c["banner"])["text"] == "Claude Apró"

    def test_disable_deployment_mode_chooser_always_emitted(self):
        # Emitted explicitly (true or false) to match a hand-crafted profile.
        c = build_gateway_mdm_config(_gateway_config())  # default False
        assert c["disableDeploymentModeChooser"] is False
        gc = _gateway_config()
        gc["disable_deployment_mode_chooser"] = True
        assert build_gateway_mdm_config(gc)["disableDeploymentModeChooser"] is True

    def test_extra_keys_merged_last(self):
        c = build_gateway_mdm_config(
            _gateway_config(),
            extra_keys={"disableEssentialTelemetry": True, "inferenceProvider": "gateway"},
        )
        assert c["disableEssentialTelemetry"] is True

    def test_empty_gateway_config_is_minimal(self):
        c = build_gateway_mdm_config({})
        assert c["inferenceProvider"] == "gateway"
        assert c["inferenceCredentialKind"] == "interactive"  # default
        # nothing else emitted
        assert "inferenceGatewayBaseUrl" not in c
        assert "inferenceModels" not in c


class TestGatewayFormatGeneration:
    def test_mobileconfig_carries_gateway_keys(self, tmp_path):
        c = build_gateway_mdm_config(_gateway_config())
        path = generate_mobileconfig(tmp_path, c)
        payload = plistlib.loads(path.read_bytes())["PayloadContent"][0]
        assert payload["PayloadType"] == "com.anthropic.claudefordesktop"
        assert payload["inferenceProvider"] == "gateway"
        assert payload["inferenceGatewayBaseUrl"] == "https://litellm.ai.apro.is/"
        # Complex values are JSON-encoded strings in the plist
        assert json.loads(payload["inferenceGatewayOidc"])["redirectPort"] == 53280

    def test_reg_file_carries_gateway_keys_as_reg_sz(self, tmp_path):
        c = build_gateway_mdm_config(_gateway_config())
        text = generate_reg_file(tmp_path, c).read_text(encoding="utf-8")
        assert r"HKEY_CURRENT_USER\SOFTWARE\Policies\Claude" in text
        assert '"inferenceProvider"="gateway"' in text
        assert '"inferenceGatewayBaseUrl"=' in text


class TestGatewayWebsearchMerge:
    def test_admin_mcp_servers_merge_with_websearch_injection(self):
        """An admin's managedMcpServers must survive websearch injection."""
        c = build_gateway_mdm_config(_gateway_config())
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
        assert "Github" in names  # admin entry preserved
        assert any(n != "Github" for n in names)  # websearch entry added


class TestBedrockUnchanged:
    """Regression: the default (bedrock) path is untouched by gateway support."""

    def test_bedrock_output_still_bedrock(self):
        c = build_mdm_config(bedrock_region="us-east-1", model_aliases=["opus", "sonnet", "haiku"])
        assert c["inferenceProvider"] == "bedrock"
        assert c["inferenceBedrockRegion"] == "us-east-1"
        assert "inferenceGatewayBaseUrl" not in c
        assert "inferenceGatewayOidc" not in c
