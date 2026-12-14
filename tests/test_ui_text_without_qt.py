"""The window's texts that Kira Terminal reuses load without Qt and match the window's."""

import subprocess
import sys

from kira.domain import image_refusals
from kira.service import image_attachments


def test_image_refusals_are_the_services_own():
    for name in image_refusals.REFUSALS:
        assert getattr(image_refusals, name) == getattr(image_attachments, name)


def test_error_texts_receipts_and_labels_import_without_qt():
    code = ("import sys\n"
            "import kira.ui.run_errors, kira.ui.service_errors, kira.ui.receipts, kira.ui.native_labels\n"
            "import kira.ui.model_catalog, kira.ui.status, kira.ui.preferences, kira.ui.text\n"
            "assert not [m for m in sys.modules if m.startswith('PySide6')], 'Qt was imported'\n"
            "from kira.ui import text\n"
            "assert text.tr('Rifiuta') == 'Rifiuta'\n"
            "text.use_language('en')\n"
            "assert text.tr('Rifiuta') == 'Decline', text.tr('Rifiuta')\n"
            "assert text.count(1234) == '1,234'\n"
            "text.use_language('it')\n"
            "assert text.count(1234) == '1.234'\n")
    subprocess.run([sys.executable, "-c", code], check=True)
