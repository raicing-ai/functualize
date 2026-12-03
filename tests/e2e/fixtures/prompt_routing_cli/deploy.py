"""A single-file prompt job for the real terminal routing contract."""

from functualize.job import Invoke, RunContext, Stdout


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
