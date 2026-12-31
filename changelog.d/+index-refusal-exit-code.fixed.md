**A `--commit` refused over dirty eligible source now exits 2, not 1.**
`scripts/index-finalize.py` reported the refusal as `failed`, hiding that the
tree itself cannot be used, contrary to its documented exit contract. It is now
reported as `commit.state = refused` with HEAD untouched and exit status 2;
other commit failures stay `failed` with exit status 1.
