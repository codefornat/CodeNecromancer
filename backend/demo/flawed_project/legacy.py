import os


def decide(value):
    if value > 0:
        if value > 10:
            return "large"
        return "small"   
    return "nonpositive"


class OldThing:
    def run(self):
        return decide(2)
