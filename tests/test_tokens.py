from segundo_lector.tokens import token_estimate, token_floor


def test_floor_counts_whitespace_units():
    assert token_floor("hola mundo") == 2
    assert token_floor("") == 0


def test_estimate_never_below_floor():
    text = "una frase corta con palabras"
    assert token_estimate(text) >= token_floor(text)
    assert token_estimate("") == 0
