"""A single-file prompt job for the real terminal routing contract."""

from functualize.job import Invoke, RunContext, Stdout
from functualize.plugin import PromptIntent, PromptRequest


def run(rc: RunContext) -> str:
    if not rc.prompts.confirm("Deploy to production?", destructive=True):
        print("cancelled")
        return "cancelled"
    region = rc.prompts.choice("Which region?", ["us-east-1", "eu-west-1"])
    print(f"region={region}")
    return f"region={region}"


def defaulted(rc: RunContext) -> str:
    region = rc.prompts.choice(
        "Default region?", ["us-east-1", "eu-west-1"], default="eu-west-1"
    )
    print(f"region={region}")
    return f"region={region}"


def interrupted(rc: RunContext) -> str:
    """Report the raw response: a guessed default must not pass for a cancel."""
    response = rc.prompts.ask(
        PromptRequest(
            "Keep the data?", intent=PromptIntent.CONFIRM_NEUTRAL, default=False
        )
    )
    print(f"value={response.value} source={response.source}")
    return response.source


def json_run(rc: RunContext, out: Stdout) -> None:
    if not rc.prompts.confirm("Deploy to production?", destructive=True):
        out.emit({"region": "cancelled"})
        return
    region = rc.prompts.choice("Which region?", ["us-east-1", "eu-west-1"])
    out.emit({"region": region})


def json_flow_run(rc: RunContext, out: Stdout, invoke: Invoke) -> None:
    """The Invoke declaration makes this job eligible for ambient flow-viz."""
    del invoke
    if not rc.prompts.confirm("Deploy to production?", destructive=True):
        out.emit({"region": "cancelled"})
        return
    region = rc.prompts.choice("Which region?", ["us-east-1", "eu-west-1"])
    out.emit({"region": region})
