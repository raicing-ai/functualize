"""Jobs of another team, and one that has no team."""

from functualize.job import job


@job(group="site", tags=["team=web", "note=two words"])
def publish() -> None:
    """Publish the site."""
    print("published")


@job(group="site")
def preview() -> None:
    """Show the site before it is published."""
    print("previewed")
