"""Three jobs that share the tags of their file."""

from functualize.job import job

JOB_TAGS = ["team=data", "area=ingest"]


@job(tags=["slow"])
def load() -> None:
    """Load the raw files."""
    print("loaded")


@job(tags=["area=billing"])
def invoices() -> None:
    """Load the invoices. This `area` replaces the one of the file."""
    print("loaded invoices")


def check() -> None:
    """Check the raw files. A job without `@job` has the tags of its file too."""
    raise RuntimeError("2 files are damaged")
