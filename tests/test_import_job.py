"""Unit tests for the import_job utility function.

Tests cover:
- Requirement 8.4: Returns single callable for function_name, or list of all public functions when None
- Requirement 8.5: Raises ImportError for non-existent paths
- Requirement 8.6: Raises LookupError for missing function names
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from functualize.app.utils import import_job


@pytest.fixture()
def job_file(tmp_path: Path) -> Path:
    """Create a temporary Python file with multiple job functions."""
    content = textwrap.dedent("""\
        def deploy():
            return "deployed"

        def rollback():
            return "rolled back"

        def _private_helper():
            return "private"

        MY_CONSTANT = 42

        class MyClass:
            pass
    """)
    file = tmp_path / "jobs.py"
    file.write_text(content)
    return file


@pytest.fixture()
def single_job_file(tmp_path: Path) -> Path:
    """Create a temporary Python file with a single job function."""
    content = textwrap.dedent("""\
        def build():
            return "built"
    """)
    file = tmp_path / "single.py"
    file.write_text(content)
    return file


@pytest.fixture()
def empty_job_file(tmp_path: Path) -> Path:
    """Create a temporary Python file with no public functions."""
    content = textwrap.dedent("""\
        _INTERNAL = "value"

        def _helper():
            pass
    """)
    file = tmp_path / "empty_jobs.py"
    file.write_text(content)
    return file


@pytest.fixture()
def spelling_file(tmp_path: Path) -> Path:
    """A file with one own public job, a private helper, and an imported function.

    ``ship_by_string`` is the file's own public job (canonical ``ship-by-string``).
    ``_private_helper`` is private and ``textwrap.dedent`` is imported, so neither
    is one of the file's own public jobs.
    """
    content = textwrap.dedent("""\
        from textwrap import dedent

        def ship_by_string():
            return "shipped"

        def ship_it():
            return "shipped-it"

        def _private_helper():
            return "private"
    """)
    file = tmp_path / "spelling.py"
    file.write_text(content)
    return file


@pytest.fixture()
def grouped_file(tmp_path: Path) -> Path:
    """A file with a module ``JOB_GROUP`` and a per-function ``@job(group=)``.

    ``provision_db`` inherits the module ``JOB_GROUP = "infra"`` -> canonical
    ``infra.provision-db``. ``rotate_keys`` declares ``@job(group="ops")``, which
    overrides the module group -> canonical ``ops.rotate-keys``.
    """
    content = textwrap.dedent("""\
        from functualize.job import job

        JOB_GROUP = "infra"

        @job(group="ops")
        def rotate_keys():
            return "rotated"

        def provision_db():
            return "provisioned"
    """)
    file = tmp_path / "grouped.py"
    file.write_text(content)
    return file


class TestImportJobSingleFunction:
    """Tests for importing a specific function by name (Requirement 8.4)."""

    def test_returns_callable_for_valid_function_name(self, job_file: Path) -> None:
        result = import_job(job_file, "deploy")
        assert callable(result)
        assert result() == "deployed"

    def test_returns_correct_function_among_multiple(self, job_file: Path) -> None:
        result = import_job(job_file, "rollback")
        assert callable(result)
        assert result() == "rolled back"

    def test_accepts_string_path(self, job_file: Path) -> None:
        result = import_job(str(job_file), "deploy")
        assert callable(result)
        assert result() == "deployed"

    def test_accepts_path_object(self, job_file: Path) -> None:
        result = import_job(job_file, "deploy")
        assert callable(result)


class TestImportJobAllFunctions:
    """Tests for importing all public functions (Requirement 8.4)."""

    def test_returns_list_of_callables_when_no_function_name(
        self, job_file: Path
    ) -> None:
        result = import_job(job_file)
        assert isinstance(result, list)
        assert all(callable(f) for f in result)

    def test_returns_only_public_functions(self, job_file: Path) -> None:
        result = import_job(job_file)
        names = [f.__name__ for f in result]
        # Should include public functions
        assert "deploy" in names
        assert "rollback" in names
        # Should exclude private functions
        assert "_private_helper" not in names

    def test_excludes_classes_and_constants(self, job_file: Path) -> None:
        result = import_job(job_file)
        names = [f.__name__ for f in result]
        assert "MyClass" not in names

    def test_returns_empty_list_for_no_public_functions(
        self, empty_job_file: Path
    ) -> None:
        result = import_job(empty_job_file)
        assert isinstance(result, list)
        assert result == []

    def test_returns_single_item_list_for_one_function(
        self, single_job_file: Path
    ) -> None:
        result = import_job(single_job_file)
        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0]() == "built"


class TestImportJobNonExistentPath:
    """Tests for ImportError on non-existent paths (Requirement 8.5)."""

    def test_raises_import_error_for_missing_file(self, tmp_path: Path) -> None:
        bad_path = tmp_path / "nonexistent.py"
        with pytest.raises(ImportError, match="Cannot import job from"):
            import_job(bad_path)

    def test_error_message_includes_path(self, tmp_path: Path) -> None:
        bad_path = tmp_path / "ghost.py"
        with pytest.raises(ImportError, match="ghost.py"):
            import_job(bad_path)

    def test_error_message_includes_file_not_found(self, tmp_path: Path) -> None:
        bad_path = tmp_path / "missing.py"
        with pytest.raises(ImportError, match="file not found"):
            import_job(bad_path)

    def test_raises_import_error_for_string_path(self, tmp_path: Path) -> None:
        bad_path = str(tmp_path / "nope.py")
        with pytest.raises(ImportError):
            import_job(bad_path)


class TestImportJobMissingFunctionName:
    """Tests for LookupError on missing function names (Requirement 8.6)."""

    def test_raises_lookup_error_for_nonexistent_function(self, job_file: Path) -> None:
        with pytest.raises(LookupError):
            import_job(job_file, "nonexistent_function")

    def test_error_message_includes_function_name(self, job_file: Path) -> None:
        with pytest.raises(LookupError, match="no_such_func"):
            import_job(job_file, "no_such_func")

    def test_error_message_includes_module_path(self, job_file: Path) -> None:
        with pytest.raises(LookupError, match="not found in module"):
            import_job(job_file, "missing_fn")

    def test_private_function_is_refused_by_explicit_name(self, job_file: Path) -> None:
        """A private name is not one of the file's own public jobs (2.1).

        Supplied-spelling resolution is scoped to the file's own public jobs, so
        a private helper never resolves: it is refused with the same
        unknown-function message.
        """
        with pytest.raises(LookupError, match="_private_helper"):
            import_job(job_file, "_private_helper")


class TestImportJobEdgeCases:
    """Edge case tests for import_job."""

    def test_directory_path_raises_import_error(self, tmp_path: Path) -> None:
        with pytest.raises(ImportError, match="not a file"):
            import_job(tmp_path)

    def test_file_with_syntax_error_raises_import_error(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "bad_syntax.py"
        bad_file.write_text("def broken(\n")
        with pytest.raises(ImportError, match="Cannot import job from"):
            import_job(bad_file)

    def test_non_callable_attribute_raises_lookup_error(self, job_file: Path) -> None:
        """A non-callable attribute (like MY_CONSTANT) should raise LookupError."""
        with pytest.raises(LookupError):
            import_job(job_file, "MY_CONSTANT")


class TestImportJobSpellingResolution:
    """Supplied-spelling resolution against the file's own public jobs (2.1).

    Every spelling the naming policy accepts reaches the one job it denotes;
    a private name or an imported function is not one of the file's own public
    jobs and is refused.
    """

    def test_python_spelling_resolves(self, spelling_file: Path) -> None:
        result = import_job(spelling_file, "ship_by_string")
        assert callable(result)
        assert result() == "shipped"

    def test_canonical_spelling_resolves(self, spelling_file: Path) -> None:
        result = import_job(spelling_file, "ship-by-string")
        assert callable(result)
        assert result() == "shipped"

    def test_camel_spelling_resolves(self, spelling_file: Path) -> None:
        result = import_job(spelling_file, "shipByString")
        assert callable(result)
        assert result() == "shipped"

    def test_pep723_spelling_resolves(self, spelling_file: Path) -> None:
        """PEP 723 supplies the job's Python name as ``job = "ship_it"``."""
        result = import_job(spelling_file, "ship_it")
        assert callable(result)
        assert result() == "shipped-it"

    def test_grouped_declaration_python_spelling(self, grouped_file: Path) -> None:
        result = import_job(grouped_file, "rotate_keys")
        assert callable(result)
        assert result() == "rotated"

    def test_grouped_declaration_canonical_spelling(self, grouped_file: Path) -> None:
        result = import_job(grouped_file, "ops.rotate-keys")
        assert callable(result)
        assert result() == "rotated"

    def test_module_job_group_canonical_spelling(self, grouped_file: Path) -> None:
        result = import_job(grouped_file, "infra.provision-db")
        assert callable(result)
        assert result() == "provisioned"

    def test_module_job_group_python_spelling(self, grouped_file: Path) -> None:
        result = import_job(grouped_file, "provision_db")
        assert callable(result)
        assert result() == "provisioned"

    def test_unknown_name_keeps_the_message(self, spelling_file: Path) -> None:
        with pytest.raises(LookupError, match="no_such_job") as excinfo:
            import_job(spelling_file, "no_such_job")
        assert (
            excinfo.value.args[0]
            == f"Function 'no_such_job' not found in module '{spelling_file}'"
        )

    def test_private_name_is_refused(self, spelling_file: Path) -> None:
        with pytest.raises(LookupError, match="_private_helper"):
            import_job(spelling_file, "_private_helper")

    def test_imported_function_is_refused(self, spelling_file: Path) -> None:
        """``dedent`` is imported into the file, so it is not one of its own jobs."""
        with pytest.raises(LookupError, match="dedent"):
            import_job(spelling_file, "dedent")
