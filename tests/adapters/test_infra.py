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
