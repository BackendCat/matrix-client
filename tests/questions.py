"""What the program asks the person, for all tests."""

import re


def question_in(said):
    """The room and the name of the last list of those who may read there, or of the last room that a name leads to."""
    asked = re.findall(r"`matrix agree '(.*?)' ([2-9a-z]{6})`", said)
    return asked[-1] if asked else None
