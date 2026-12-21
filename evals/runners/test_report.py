"""Run the whole offline test suite and write docs/test-report.md (scenario matrix).

python -m evals.runners.test_report
"""

from __future__ import annotations

import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUITES = {
    "tests/scenarios/test_rag_scenarios.py": "RAG optimisation layer and retrieval fallback",
    "tests/scenarios/test_model_resilience.py": "Fallback models, timeouts, circuit breakers, budgets, cost",
    "tests/scenarios/test_cache_memory.py": "Caching (exact, semantic, Redis) and conversation memory",
    "tests/scenarios/test_safety_scenarios.py": "Guardrails, content safety, red team",
    "tests/scenarios/test_case_scenarios.py": "Case agents: supervisor, parallel, reflection, HITL",
    "tests/scenarios/test_tools_mcp.py": "Tool registry and MCP server",
    "tests/scenarios/test_api_platform.py": "API platform: auth, tenancy, rate limits, idempotency, metrics",
    "tests/adapters/test_azure_adapters.py": "Azure adapters against mocked HTTP",
    "tests/adapters/test_infra.py": "Infrastructure as code",
    "tests/adapters/test_keyless.py": "Keyless Azure: code, infrastructure, identity",
    "tests/scenarios/test_ai_engineering.py": "Harness, context, tools, memory, guardrails, tracing, review",
}


def main() -> None:
    xml_path = ROOT / "evals/results/junit.xml"
    xml_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.time()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml_path}"], cwd=ROOT
    )
    root = ET.parse(xml_path).getroot()
    by_file: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for case in root.iter("testcase"):
        file = case.get("classname", "").replace(".", "/") + ".py"
        status = (
            "fail"
            if case.find("failure") is not None or case.find("error") is not None
            else ("skip" if case.find("skipped") is not None else "pass")
        )
        by_file[file].append((case.get("name", ""), status))
    total = sum(len(v) for v in by_file.values())
    passed = sum(s == "pass" for v in by_file.values() for _, s in v)
    skipped = sum(s == "skip" for v in by_file.values() for _, s in v)
    lines = [
        "# Offline test report",
        "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')} · {total} tests · {passed} passed · "
        f"{skipped} skipped · {total - passed - skipped} failed · {time.time() - start:.0f} s · "
        "no network, no Azure subscription, fake models",
        "",
        "| Suite | Area | Passed |",
        "|---|---|---|",
    ]
    for file in sorted(by_file):
        cases = by_file[file]
        ok = sum(s == "pass" for _, s in cases)
        lines.append(f"| `{file}` | {SUITES.get(file, 'Unit and contract')} | {ok}/{len(cases)} |")
    for file in sorted(by_file):
        if file not in SUITES:
            continue
        lines += ["", f"## {SUITES[file]}", f"`{file}`", ""]
        icon = {"pass": "✅", "skip": "⏭️", "fail": "❌"}
        lines += [f"- {icon[s]} {n}" for n, s in by_file[file]]
    (ROOT / "docs/test-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{passed}/{total} passed; report: docs/test-report.md")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
