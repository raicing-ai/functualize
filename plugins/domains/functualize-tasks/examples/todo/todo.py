"""Track work items through the Tasks capability.

`tasks: Tasks` is injected by the framework: with `functualize-tasks-local`
installed, the sole provider is selected and the job receives a `Tasks` backed
by it. Nothing in the job constructs one, and the caller never supplies it.

Run with:
    func todo.py plan_release

In a unit test, pass a `MockTasks` (see `test_todo.py`).
"""

from functualize_tasks import Tasks, TaskStatus

from functualize.job import RunContext


def plan_release(tasks: Tasks, rc: RunContext) -> list[str]:
    """Create a small release checklist and complete the first item."""
    build_id = tasks.add("Build artifacts")
    tasks.add("Run smoke tests")
    tasks.add("Tag release")

    tasks.update(build_id, status=TaskStatus.DONE)
    rc.log("Build artifacts: done")

    remaining = [t.title for t in tasks.list() if t.status is not TaskStatus.DONE]
    rc.log(f"Remaining: {', '.join(remaining)}")
    return remaining
