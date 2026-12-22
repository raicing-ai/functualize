# Parcel route

| Scenario | Command | Needs |
| --- | --- | --- |
| Route a parcel with Jev | `uv run python plugins/domains/functualize-decision-jev/examples/parcel_route/parcel_route.py` | An installed Jev plugin and `JEV_API_KEY`; set `JEV_ENDPOINT` if using a compatible service other than the default. |
| Route without a key | `env -u JEV_API_KEY uv run python plugins/domains/functualize-decision-jev/examples/parcel_route/parcel_route.py` | The installed plugin; the declared fallback handles the request offline. |
| Hermetic verification | `uv run pytest plugins/domains/functualize-decision-jev/examples/ -v` | Workspace dependencies; the test serves recorded Jev responses on loopback and uses a fake key. No network service or account is needed. |

Run the commands from the repository root after `uv sync --all-packages`. The
scenario declares a `ChoiceDecision` on a workflow gate. Jev proposes a route;
the gate applies its own threshold and fallback. Output has the form
`route=<declared option>  decided_by=<decision|fallback>`. Without a key, it
also prints `detail=jev not_configured: JEV_API_KEY is not set`. A live service
may propose either declared route, and the gate may still use the fallback.
