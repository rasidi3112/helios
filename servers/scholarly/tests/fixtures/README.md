# Recorded OpenAlex responses

These files are real responses from the OpenAlex API, recorded on 2026-11-28 with `OpenAlexClient(cache_dir=…)`. The recordings:
- used no API key and a generic `User-Agent`;
- sent no email address or other personal details.

Each file holds:
- the request it answers (path and parameters, never a key);
- the date it was recorded;
- what OpenAlex charged for it;
- the response.

The file name is a readable label plus a hash of the exact request. The client derives that name from the request, so a fixture is found only by the request that produced it.

| File | Request | Matches | Cost |
|---|---|---|---|
| `search_drought-adaptation-rice-farmers-khon-kaen_57f15b86a8bd.json` | `search_works` "drought adaptation rice farmers Khon Kaen", limit 5 | 531 | $0.001 |
| `search_drought-adaptation-rice-farmers-thailand_ecdc316b5174.json` | the same search widened to "… Thailand" | 12,147 | $0.001 |
| `search_drought-adaptation-rice-farmers-vientiane_36018e7148aa.json` | "drought adaptation rice farmers Vientiane", limit 5 | 549 | $0.001 |
| `work_doi-10-1038-s41598-021-88405-2_13e25b4e7ba6.json` | `get_work` 10.1038/s41598-021-88405-2 (W3159163914), with its abstract index | 1 work | $0 |

The search queries are exactly what the planner (`rules-v2`) builds for "What does research say about drought adaptation by rice farmers in Khon Kaen and Vientiane?" and its country fallback. Tests and offline demos read these files through `HELIOS_SCHOLARLY_FIXTURES` or `OpenAlexClient(fixtures_dir=…)`, so no test calls the live service.

**Changed from the raw response:** the free-text `meta.notice` was removed before storing. It is advice OpenAlex addresses to readers of the response, including a suggestion that an AI agent request an API key using its user's email address. It is not data, and the client never passes it on.

**Re-recording:** delete a file and run the matching search once with a cache directory pointing here. For example:

```bash
uv run python -m helios_scholarly search "drought adaptation rice farmers Khon Kaen" --limit 5 --cache-dir servers/scholarly/tests/fixtures
```

Anonymous searches are sometimes rate-limited (HTTP 429, "retry after 40 s"). A free key of your own, set as `OPENALEX_API_KEY`, has a separate allowance; create it at <https://openalex.org/settings/api>.

**Licence:** the metadata is from OpenAlex (<https://openalex.org>), released under CC0 1.0. Abstracts, rebuilt by `get_work` from OpenAlex's inverted index, are the publisher's text and not part of that release. Helios keeps them out of claims and deliverables.
