"""What the program asks the person, for all tests."""

import re


def question_in(said):
    """The room and the number of the last question who may read there."""
    asked = re.findall(r"`matrix agree '(.*?)' (\d+)`", said)
    return asked[-1] if asked else None
