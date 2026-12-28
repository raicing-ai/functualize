"""Three jobs that share the tags of their file."""

from functualize.job import RunContext, job

JOB_TAGS = ["team=data", "area=ingest"]


@job(tags=["slow"])
def load() -> None:
    """Load the raw files."""
    print("loaded")


@job(tags=["area=billing"])
def invoices(rc: RunContext) -> None:
    """Load the invoices. This `area` replaces the one of the file."""
    amounts = [120, None, 80]
    if None in amounts:
        # Known only now. `load` starts later, so it gets the tag too.
        rc.tag("quality=suspect", children=True)
    rc.invoke("load")
    print("loaded invoices")


def check() -> None:
    """Check the raw files. A job without `@job` has the tags of its file too."""
    raise RuntimeError("2 files are damaged")
