# vault-remove-exact-job

Status: approved by the maintainer, 2026-12-24, for 0.5.1.

## Problem

A job name without a group is completed to the one grouped job that ends in it.
After job `d` moved into group `deploy`, `vault remove --job d` therefore deleted
the live entry of `deploy.d` and left the old entry of `d`, which no command could
remove. `vault inspect --job d` described the entry of `deploy.d`.

## Behavior

- **B1.** `vault remove` removes the entry stored under the name typed, in either
  spelling. It never removes the entry of another job.
- **B2.** When nothing is stored for that name and the job it is short for has an
  entry in the same environment, the command refuses (`short_job_name`) and gives
  the full address. Not chosen: removing that entry, because running a clean-up
  twice would then delete a live secret.
- **B3.** `vault inspect` describes the entry of the name typed when there is one.
  Otherwise the short name still finds the job, and the report names it.
- **B4.** `vault put`, and `vault sync` for a block with only `job`, keep completing
  a short name and report the full address. `vault put` replaces only with
  `--replace`, and `vault sync` never replaces a value stored by hand. Refusing
  would break config files that work today.

## Acceptance

Through `func`, with a job moved into a group: the old entry goes and the job keeps
its secret; a second run refuses; `inspect` names the entry it describes.
