from segundo_lector.textnorm import normalize, quote_in


def test_normalize_folds_line_wraps_and_quotes():
    assert normalize("non-\nfirm  export") == "non-firm export"
    assert normalize("“Death Star”") == '"Death Star"'
    assert normalize("a  b\n c") == "a b c"


def test_quote_in_accepts_real_and_rejects_fake():
    source = "The trading strategy known as load shift involves\ncreating congestion."
    assert quote_in("load shift involves creating", source)
    assert not quote_in("load shift involves avoiding", source)
