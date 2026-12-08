# Recorded NASA POWER responses

These files are real responses from the NASA POWER Climatology API (v2.10.2), recorded with:

```
https://power.larc.nasa.gov/api/temporal/climatology/point?parameters=PRECTOTCORR,T2M&community=AG&latitude=<lat>&longitude=<lon>&format=JSON
```

Khon Kaen and Vientiane were recorded on 2026-11-28. The other ten gazetteer places were recorded on 2026-12-08, with the same request. Each file is the representative point from `servers/geo/src/helios_geo/data/gazetteer.json`.

| File | Point | Recorded |
|---|---|---|
| `climatology_16.4419_102.8360.json` | Khon Kaen, Thailand | 2026-11-28 |
| `climatology_13.7563_100.5018.json` | Bangkok, Thailand | 2026-12-08 |
| `climatology_18.7883_98.9853.json` | Chiang Mai, Thailand | 2026-12-08 |
| `climatology_15.2287_104.8564.json` | Ubon Ratchathani, Thailand | 2026-12-08 |
| `climatology_17.9757_102.6331.json` | Vientiane, Lao PDR | 2026-11-28 |
| `climatology_16.5703_104.7622.json` | Savannakhet, Lao PDR | 2026-12-08 |
| `climatology_11.5564_104.9282.json` | Phnom Penh, Cambodia | 2026-12-08 |
| `climatology_21.0285_105.8542.json` | Hanoi, Vietnam | 2026-12-08 |
| `climatology_10.0452_105.7469.json` | Can Tho, Vietnam | 2026-12-08 |
| `climatology_-7.7956_110.3695.json` | Yogyakarta, Indonesia | 2026-12-08 |
| `climatology_-1.2921_36.8219.json` | Nairobi, Kenya | 2026-12-08 |
| `climatology_-13.5319_-71.9675.json` | Cusco, Peru | 2026-12-08 |

Tests and offline demos use them through `HELIOS_CLIMATE_FIXTURES` or `PowerClient(fixtures_dir=…)`, so no test calls the live service. Offline inquiries can now answer climate questions for every place in the sample gazetteer.

These data were obtained from the NASA Langley Research Center (LaRC) POWER Project funded through the NASA Earth Science/Applied Science Program.
