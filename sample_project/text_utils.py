"""Small text helpers."""


def word_count(text):
    return len(text.split())


# TODO: handle punctuation and unicode properly
def normalize_title(text):
    words = text.strip().split()
    result = []
    for w in words:
        result.append(w[0].upper() + w[1:].lower())
    return " ".join(result)


def normalize_heading(text):
    words = text.strip().split()
    result = []
    for w in words:
        result.append(w[0].upper() + w[1:].lower())
    return " ".join(result)


def slugify(text):
    return "-".join(text.lower().split())
