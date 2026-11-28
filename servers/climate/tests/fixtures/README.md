# Recorded NASA POWER responses

These files are real responses from the NASA POWER Climatology API (v2.10.2), recorded on 2026-11-28 with:

```
https://power.larc.nasa.gov/api/temporal/climatology/point?parameters=PRECTOTCORR,T2M&community=AG&latitude=<lat>&longitude=<lon>&format=JSON
```

| File | Point |
|---|---|
| `climatology_16.4419_102.8360.json` | Khon Kaen, Thailand (gazetteer representative point) |
| `climatology_17.9757_102.6331.json` | Vientiane, Lao PDR (gazetteer representative point) |

Tests and offline demos use them through `HELIOS_CLIMATE_FIXTURES` or `PowerClient(fixtures_dir=…)`, so no test calls the live service.

These data were obtained from the NASA Langley Research Center (LaRC) POWER Project funded through the NASA Earth Science/Applied Science Program.
