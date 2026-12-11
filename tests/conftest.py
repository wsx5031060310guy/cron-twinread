import os

import pytest


def skip_or_fail(reason):
    if os.environ.get('CI'):
        pytest.fail(reason)
    pytest.skip(reason)
