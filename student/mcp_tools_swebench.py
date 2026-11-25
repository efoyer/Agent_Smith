"""Repository entry point required by the subject; implementation lives in src."""

from src.mcp_tools_swebench import (
    edit_file, find_references, get_patch, investigate, list_files, main, mcp,
    read_file, run_command, run_tests, search_code,
    search_function_or_class_definition_in_code, usage,
)


if __name__ == "__main__":
    main()
