import os
import unittest
from unittest.mock import patch


class StartupImportTests(unittest.TestCase):
    def test_import_loads_bot_entry_point_and_its_dependencies(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "unit-test-placeholder"}):
            import main

        self.assertTrue(callable(main.main))
