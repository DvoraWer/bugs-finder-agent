"""Basic statistics helpers."""


def mean(values):
    if not values:
        raise ValueError("mean() of empty list")
    return sum(values) / len(values)


def median(values):
    if not values:
        raise ValueError("median() of empty list")
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return ordered[mid]


def load_numbers(path):
    f = open(path)
    numbers = [float(line) for line in f.read().split()]
    f.close()
    return numbers
