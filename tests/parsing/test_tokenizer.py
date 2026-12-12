import pytest

from xdb.errors import XdbError
from xdb.parsing.tokenizer import tokenize


def kinds(text):
    return [(t.kind, t.value) for t in tokenize(text)]


def test_comma_and_semicolon_inside_quotes_stay_in_one_token():
    assert kinds("'a, b; c'") == [("STRING", "a, b; c")]


def test_numbers_negative_and_float():
    assert kinds("5 -3 2.5") == [("NUMBER", 5), ("NUMBER", -3), ("NUMBER", 2.5)]


def test_bare_date_is_a_single_word():
    assert kinds("2024-01-31") == [("WORD", "2024-01-31")]


def test_symbols_and_two_char_operators():
    assert [v for _, v in kinds("a=1, b!=2")] == ["a", "=", 1, ",", "b", "!=", 2]


def test_escaped_and_doubled_quotes():
    assert kinds("'it''s'") == [("STRING", "it's")]
    assert kinds(r"'it\'s'") == [("STRING", "it's")]


def test_unterminated_string_gives_clear_error():
    with pytest.raises(XdbError, match="never closed"):
        tokenize("include t ('oops")
