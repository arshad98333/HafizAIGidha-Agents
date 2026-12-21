from ghidha_agents import prompts
from ghidha_domain.budget import ASK_LIMITS, Budget


def test_every_prompt_has_a_version_header():
    for pid in ("ask_system", "understand", "judge"):
        p = prompts.load(pid)
        assert p.version and p.text


def test_budget_blocks_after_limit():
    b = Budget(limits=ASK_LIMITS)
    for _ in range(ASK_LIMITS.model_calls):
        assert b.can_call()[0]
        b = b.spend(100)
    assert b.can_call() == (False, "budget:model_calls")


def test_budget_blocks_on_tokens():
    assert Budget(limits=ASK_LIMITS).can_call(13_000) == (False, "budget:tokens")
