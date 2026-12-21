from ghidha_rag.glossary import detect_jurisdictions, expand_query
from ghidha_rag.normalize import detect_language, match_form, normalize_arabic, tokens


def test_diacritics_tatweel_and_alef_forms():
    assert normalize_arabic("إِسْتِيـــراد") == "استيراد"
    assert normalize_arabic("آمن أو إلى") == "امن او الى"


def test_match_form_folds_ya_and_ta_marbuta():
    assert match_form("الشحنة إلى") == "الشحنه الي"


def test_arabic_indic_digits_become_ascii():
    assert normalize_arabic("٨°") == "8°"
    assert "8" in tokens("درجة ٨ مئوية")


def test_language_detection():
    assert detect_language("ما هي شروط الاستيراد؟") == "ar"
    assert detect_language("What are the import rules?") == "en"
    assert detect_language("SFDA شو تطلب للـ labelling") == "mixed"


def test_city_names_map_to_jurisdiction():
    assert detect_jurisdictions("yogurt in Dubai") == ["AE"]
    assert detect_jurisdictions("شحنة في الرياض") == ["SA"]
    assert set(detect_jurisdictions("Doha and Kuwait")) == {"QA", "KW"}


def test_arabic_terms_expand_to_english():
    assert "yogurt" in expand_query("شحنة زبادي")
    assert "penalty" in expand_query("ما هي الغرامة")
    assert "fine" not in expand_query("please define the scope")
