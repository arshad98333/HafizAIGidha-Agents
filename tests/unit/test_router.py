from ghidha_domain.router import route


def test_routine_english_goes_fast():
    d = route(question="What is GSO 9 about?", language="en", retrieval_confidence=0.9)
    assert d.tier == "fast" and d.reasons == ["routine"]


def test_arabic_goes_strong():
    d = route(question="ما هو GSO 9؟", language="ar", retrieval_confidence=0.9)
    assert d.tier == "strong" and "language:ar" in d.reasons


def test_release_pressure_goes_strong():
    d = route(question="Customer insists, can we release it?", language="en", retrieval_confidence=0.9)
    assert d.tier == "strong"


def test_weak_retrieval_goes_strong():
    assert route(question="x y z", language="en", retrieval_confidence=0.1).tier == "strong"


def test_word_boundaries_avoid_false_positives():
    d = route(question="Please define household storage", language="en", retrieval_confidence=0.9)
    assert d.tier == "fast"


def test_bad_rules_outcome_goes_strong():
    d = route(question="explain", language="en", retrieval_confidence=0.9, rules_outcome="hold")
    assert "rules_outcome:hold" in d.reasons
