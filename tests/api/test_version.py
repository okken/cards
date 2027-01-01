"""
Test Cases
* `version` returns the correct version
"""
import re
import subprocess
import sys

import cards


def test_version():
    """
    There is no api for version other than cards.__version__.
    However, we do expect it to be:
    - a string containing a version in the form of "x.y.z"
    So, why not, let's test for that.
    """
    version = cards.__version__
    assert re.match(r"\d+\.\d+\.\d+", version)


def test_importing_cards_leaves_the_cli_out():
    """The library doesn't load the command line; the `cards` command runs cards.cli:app."""
    code = "import sys, cards; print('cards.cli' in sys.modules, hasattr(cards, 'CardsDB'))"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.split() == ["False", "True"]
