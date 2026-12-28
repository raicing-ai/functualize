**`scripts/index-session.py` takes `--json`.** It prints one JSON object, with
`root` and each target's `state` and `detail` under `checks`, instead of one
line per target, and with `--mode ensure` adds what each rebuilt target ended
as under `ensured`. Before, the flag was refused with exit status 2, so a
post-checkout hook that asked for it could never tell a fresh checkout from a
stale one and always fell through to a full `ensure`.
