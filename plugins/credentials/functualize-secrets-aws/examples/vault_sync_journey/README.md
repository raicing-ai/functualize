# vault_sync_journey

The whole published flow against a local AWS emulator: two secrets declared in
`config.base.toml`, checked with `preflight.py`, fetched once by
`func builtin vault sync`, then read by the `deploy` job with no network.

```bash
# 1. A local emulator (no AWS account needed), and the example's secrets in it.
docker run -d --name functualize-secrets-aws-floci -p 127.0.0.1:4576:4566 \
  floci/floci@sha256:a0fbf944d7f338cc0856f1ef83831ea749ff2be71956eb7a7fce08fc21458e19
export AWS_ENDPOINT_URL=http://localhost:4576
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
python seed.py

# 2. Can every declared secret be read? (stores nothing)
python preflight.py

# 3. Fill the vault, then run the job.
export FUNCTUALIZE_VAULT_KEY=$(func builtin vault keygen)
func builtin vault sync
func deploy
```

`func deploy` prints a fingerprint of each value, the same ones `preflight.py`
printed. Run it again with the emulator stopped: it still works, because a job
reads the vault and never AWS.

Against real AWS, skip step 1, create the two secrets yourself and drop
`AWS_ENDPOINT_URL`; nothing else changes.
