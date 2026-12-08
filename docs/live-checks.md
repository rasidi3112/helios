# Live checks

CI runs the Compose stack from recorded responses only. This note is the record of the live checks from the v0.4.0 work, on 8 December 2026.

## Docker Compose with live NASA POWER and OpenAlex

The image was built once, then the stack was run without the offline override:

```bash
docker build -f deploy/compose/Dockerfile -t helios:dev .
```

```bash
docker compose -f deploy/compose/docker-compose.yml run --rm inquiry \
  "What does research say about drought adaptation by rice farmers in Bangkok?"
```

The inquiry finished in run `run_01M99RPG55NJARR15XJRKC976M`.

- Bangkok was resolved, and all 4 research questions were answered.
- 8 claims, all `verified` by the citation rules. The provenance chain and the world history both verified (30 events).
- NASA POWER climatology for Bangkok's representative point: about 1,362 mm a year, rainy season May to October, September the wettest month and December the driest. The period reported by POWER was January 2001 – December 2025.
- OpenAlex search for “drought adaptation rice farmers Bangkok” matched 3,150 works. The scholarly call was the only metered cost, $0.001 of the $1.00 budget.
- No model was called.

The same question, run on the host with no fixtures and no Docker, produced the same OpenAlex count and the same Bangkok rainfall normals. That host run was `run_01M99R88PAX015MD5WQDBZE4YR`.

The first Compose attempt timed out opening Postgres. The services themselves became healthy; the one-off inquiry container could not complete a TCP connection to Postgres until the host forwarded traffic between containers. After that, the run above succeeded. This was a property of that machine's firewall, not of the Compose file.

## Model-backed options

Not run. The model-written brief, the citation second opinion, the model debater and model translation still have no live-model result. On 8 December 2026 the check had no `ANTHROPIC_API_KEY` and no OpenAI-compatible key, so it was not invented. The options remain covered only by tests that use scripted stand-ins.
