# Recorded World Bank responses

These files are unmodified responses from the World Bank Indicators API, recorded on 2026-12-10 with:

```
https://api.worldbank.org/v2/country/<ISO3>/indicator/SP.POP.TOTL?format=json&mrnev=1
```

`mrnev=1` asks for the most recent non-empty value. Each file is one country in the sample gazetteer. The indicator is `SP.POP.TOTL` (Population, total): the population of the country, not of a province or other administrative area.

| File | Country | Year | Value |
|---|---|---|---|
| `SP.POP.TOTL_THA.json` | Thailand | 2025 | 71619863 |
| `SP.POP.TOTL_LAO.json` | Lao PDR | 2025 | 7873046 |
| `SP.POP.TOTL_KHM.json` | Cambodia | 2025 | 17847982 |
| `SP.POP.TOTL_VNM.json` | Viet Nam | 2025 | 101598527 |
| `SP.POP.TOTL_IDN.json` | Indonesia | 2025 | 285721236 |
| `SP.POP.TOTL_KEN.json` | Kenya | 2025 | 57532493 |
| `SP.POP.TOTL_PER.json` | Peru | 2025 | 34576665 |

The API reported `lastupdated` of 2026-11-11 on these responses. Tests and offline demos use them through `HELIOS_STATS_FIXTURES` or `WorldBankClient(fixtures_dir=…)`, so no test calls the live service.

World Bank World Development Indicators are licensed under the Creative Commons Attribution 4.0 International license (CC BY 4.0). These copies keep the API's own country names and values. Attribute the World Bank as the source, and do not present a figure as the population of an administrative area.
