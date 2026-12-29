**An `async def` job now fails instead of reporting success without running.**
Functualize runs jobs synchronously, so the body of an async job, workflow or
step never ran, yet the command exited with 0 and the terminal UI showed "Done".
It is now refused with a message that says what to write:

```python
def fetch() -> str:
    return asyncio.run(fetch_all())
```

Registering an async hook, event subscriber or middleware raises `TypeError`,
because it never ran either.
