"""Configuration model for the flow visualization plugin."""

from pydantic import BaseModel


class FlowVizConfig(BaseModel):
    """Read from the project's ``[flow-viz]`` configuration section."""

    enabled: bool = True
