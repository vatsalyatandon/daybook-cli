import re
import unittest
from pathlib import Path


class PackagingTests(unittest.TestCase):
    def test_console_scripts_expose_both_command_names(self):
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        self.assertRegex(
            text, r'(?m)^daybook = "daybook\.cli:main"$'
        )
        self.assertRegex(
            text, r'(?m)^daybook-cli = "daybook\.cli:main"$'
        )


if __name__ == "__main__":
    unittest.main()
