"""Infrastructure as code: Bicep compiles and the APIM policy is valid XML."""

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_apim_policy_is_well_formed_and_has_the_resilience_controls():
    xml = (ROOT / "infra/policies/openai-gateway.xml").read_text()
    root = ET.fromstring(re.sub(r"\{\{[^}]+\}\}", "x", xml))
    tags = {el.tag for el in root.iter()}
    assert {
        "validate-azure-ad-token",
        "authentication-managed-identity",
        "llm-token-limit",
        "llm-emit-token-metric",
        "retry",
        "set-backend-service",
    } <= tags
    retry = next(root.iter("retry"))
    assert retry.get("count") == "1"  # exactly one retry layer


@pytest.mark.skipif(
    not (shutil.which("bicep") or shutil.which("az") or Path("/tmp/bicep").exists()),
    reason="Bicep CLI not installed",
)
def test_bicep_compiles():
    exe = shutil.which("bicep") or ("/tmp/bicep" if Path("/tmp/bicep").exists() else None)
    cmd = (
        [exe, "build", "infra/main.bicep", "--stdout"]
        if exe
        else ["az", "bicep", "build", "--file", "infra/main.bicep", "--stdout"]
    )
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr


def test_alert_queries_use_the_app_insights_schema_they_are_scoped_to():
    """Alerts are scoped to the App Insights resource, so they must use its classic tables
    (`traces`, `customDimensions`). Workspace table names (`AppTraces`, `Properties`) fail
    validation at deployment (found on the first `azd provision`, 2026-12-21)."""
    bicep = (ROOT / "infra/modules/monitoring.bicep").read_text()
    queries = re.findall(r"query: '([^']+)'", bicep)
    assert len(queries) == 4
    for q in queries:
        assert q.startswith("traces | where message ==") and "AppTraces" not in q and "Properties." not in q
    assert "scopes: [ appInsights.id ]" in bicep


# ------------------------------------------------------------------ web UI sign-in registration


def _infra(rel: str) -> str:
    return (ROOT / "infra" / rel).read_text()


def test_signin_app_is_a_secretless_single_tenant_spa():
    bicep = _infra("modules/signin-app.bicep")
    assert "signInAudience: 'AzureADMyOrg'" in bicep  # the API pins this tenant's issuer
    assert "spa: { redirectUris:" in bicep  # PKCE code flow, no implicit grant
    assert not re.search(r"passwordCredentials|keyCredentials|addPassword|implicitGrant", bicep)
    assert "scope: 'openid profile email'" in bicep  # consent covers sign-in scopes only
    assert "uniqueName:" in bicep  # idempotent across azd up runs


def test_localhost_sign_in_pages_are_never_registered_in_prod():
    assert "allowLocalhost ? localRedirects : []" in _infra("modules/signin-app.bicep")
    assert "allowLocalhostSignIn: stage != 'prod'" in _infra("main.bicep")


def test_signin_outputs_do_not_feed_back_into_parameters():
    # azd writes outputs to the environment; an output named like the entraSpaClientId input
    # would turn the next deploy into "use existing app" and stop managing the registration.
    params = _infra("main.parameters.json")
    outputs = re.findall(r"^output (\w+) ", _infra("main.bicep"), re.M)
    assert "GHIDHA_SIGNIN_CLIENT_ID" in outputs
    for name in ("GHIDHA_SIGNIN_CLIENT_ID", "GHIDHA_SIGNIN_AUTHORITY"):
        assert "${" + name not in params, name
    assert "output GHIDHA_ENTRA_SPA_CLIENT_ID" not in _infra("main.bicep")


def test_graph_extension_is_pinned():
    config = _infra("bicepconfig.json")
    assert "br:mcr.microsoft.com/bicep/extensions/microsoftgraph/v1.0:1.0.0" in config


def test_postgres_is_reachable_from_the_api_but_only_with_entra():
    # A public server with no firewall rule refused the API's connections and it never started.
    bicep = _infra("modules/postgres.bicep")
    assert "flexibleServers/firewallRules" in bicep
    assert "startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0'" in bicep  # Azure services only
    assert "255.255.255.255" not in bicep
    assert "passwordAuth: 'Disabled'" in bicep


def test_each_deploy_serves_its_own_revision():
    # Multiple-revision mode with no traffic rules kept 100% of traffic on the first revision,
    # the placeholder image, so deployed code never received a request.
    bicep = _infra("modules/containerapps.bicep")
    assert "activeRevisionsMode: 'Single'" in bicep
    assert "maxInactiveRevisions: 0" in bicep  # no old versions kept around
    assert "type: 'Startup'" in bicep  # slow start is not killed by the liveness probe
