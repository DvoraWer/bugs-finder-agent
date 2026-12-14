from text_utils import normalize_title, word_count


def test_word_count():
    assert word_count("a b  c") == 3


def test_normalize_title():
    assert normalize_title("hello WORLD") == "Hello World"
