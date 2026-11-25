import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src import mcp_tools_swebench as swebench


class SymbolSearchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        environment = patch.dict(os.environ, {"TESTBED_PATH": str(self.root)})
        environment.start()
        self.addCleanup(environment.stop)

    def write_source(self, filename, source):
        path = self.root / filename
        path.write_text(source, encoding="utf-8")
        return path

    def assert_matches(self, result, path, source, line_numbers):
        lines = source.splitlines()
        expected = [
            f"{path}:{line} {lines[line - 1].strip()}"
            for line in line_numbers
        ]
        self.assertEqual(result.splitlines(), expected)

    def test_definitions_match_exact_names_including_nested_async(self):
        source = (
            "# class Foo:\n"
            '"""def Foo():\n'
            "class Foo:\n"
            "    pass\n"
            '"""\n'
            "class FooBar:\n"
            "    pass\n"
            "class Foo:\n"
            "    pass\n"
            "def container():\n"
            "    async def Foo():\n"
            "        pass\n"
            "    return Foo\n"
            "def Foo ():\n"
            "    pass\n"
        )
        path = self.write_source("definitions.py", source)

        self.assert_matches(
            swebench.search_function_or_class_definition_in_code("Foo"),
            path, source, [8, 11, 14],
        )
        self.assertEqual(
            swebench.search_function_or_class_definition_in_code("Missing"),
            "not file found !",
        )

    def test_references_only_match_exact_name_and_attribute_reads(self):
        source = (
            "def foo():\n"
            '    """foo()"""\n'
            "    pass\n"
            "def foobar():\n"
            "    pass\n"
            "# foo()\n"
            'text = "foo()"\n'
            "foobar()\n"
            "obj.foobar()\n"
            "foo = other\n"
            "obj.foo = other\n"
            "def wrapper(foo):\n"
            "    pass\n"
            "import foo\n"
            "from package import foo\n"
            "foo()\n"
            "obj.foo()\n"
            "callback = foo\n"
            "@foo\n"
            "def decorated():\n"
            "    pass\n"
            "class Child(foo):\n"
            "    pass\n"
            "def typed(value: foo) -> foo:\n"
            "    pass\n"
            'text = f"foo literal {foo()}"\n'
            "foo(); foo(); obj.foo()\n"
        )
        path = self.write_source("symbols.py", source)

        self.assert_matches(
            swebench.find_references("foo", "symbols.py", 1),
            path, source, [16, 17, 18, 19, 22, 24, 26, 27],
        )
        self.assertEqual(
            swebench.find_references("missing", "symbols.py", 1),
            "not file found !",
        )

    def test_references_are_deduplicated_and_ordered_by_source_line(self):
        source = "if condition:\n    foo(); foo()\nfoo()\n"
        path = self.write_source("uses.py", source)

        self.assert_matches(
            swebench.find_references("foo", "definition.py", 1),
            path, source, [2, 3],
        )

    def test_multiline_attribute_uses_the_attribute_identifier_line(self):
        source = "def foo(): pass\nresult = (\n    obj\n    .foo\n)()\n"
        path = self.write_source("multiline.py", source)

        self.assert_matches(
            swebench.find_references("foo", "multiline.py", 1),
            path, source, [4],
        )

    def test_exclusion_is_limited_to_the_given_file_and_line(self):
        self.write_source("definition.py", "def foo(): pass\n")
        source = "foo()\nfoo()\n"
        path = self.write_source("uses.py", source)

        for filepath in ("uses.py", "/testbed/uses.py", str(path)):
            with self.subTest(filepath=filepath):
                self.assert_matches(
                    swebench.find_references("foo", filepath, 1),
                    path, source, [2],
                )

        self.assert_matches(
            swebench.find_references("foo", "/testbed/definition.py", 1),
            path, source, [1, 2],
        )

    def test_invalid_and_unreadable_files_do_not_hide_valid_results(self):
        source = "def foo(): pass\nfoo()\n"
        path = self.write_source("valid.py", source)
        self.write_source("syntax_error.py", "def foo(:\nfoo()\n")
        self.write_source("unreadable.py", source)
        (self.root / "bad_utf8.py").write_bytes(b"# \xff\nfoo()\n")
        self.write_source("bad_encoding.py", "# coding: nonexistent\nfoo()\n")
        open_source = swebench.tokenize.open

        def read_unless_unreadable(filepath):
            if Path(filepath).name == "unreadable.py":
                raise PermissionError("unreadable fixture")
            return open_source(filepath)

        with patch.object(swebench.tokenize, "open", read_unless_unreadable):
            self.assert_matches(
                swebench.search_function_or_class_definition_in_code("foo"),
                path, source, [1],
            )
            self.assert_matches(
                swebench.find_references("foo", "valid.py", 1),
                path, source, [2],
            )

    def test_python_source_encoding_declaration_is_respected(self):
        source = "# coding: latin-1\n# café\ndef foo(): pass\nfoo()\n"
        path = self.root / "latin1.py"
        path.write_bytes(source.encode("latin-1"))

        self.assert_matches(
            swebench.search_function_or_class_definition_in_code("foo"),
            path, source, [3],
        )
        self.assert_matches(
            swebench.find_references("foo", "latin1.py", 3),
            path, source, [4],
        )


if __name__ == "__main__":
    unittest.main()
