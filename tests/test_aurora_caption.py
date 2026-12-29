"""Check the menu colors used for the native window frame."""

import pytest

from kira.ui.windows_caption import _colorref


@pytest.mark.parametrize("color,expected", [
    ("#0d101a", 0x1A100D), ("#edf0f7", 0xF7F0ED), ("#f3f5fc", 0xFCF5F3),
])
def test_windows_caption_color(color, expected):
    assert _colorref(color) == expected
