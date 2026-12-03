"""Readable value labels without a dependency cycle."""
from . import repository

LABELS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
    7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven",
}


def label(value):
    """Return the known label or the unknown marker."""
    return LABELS.get(value, "unknown")
