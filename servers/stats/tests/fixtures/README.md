# Recorded World Bank responses

These files are unmodified responses from the World Bank Indicators API. `mrnev=1` asks for the most recent non-empty value. Each file is one country in the sample gazetteer. Tests and offline demos use them through `HELIOS_STATS_FIXTURES` or `WorldBankClient(fixtures_dir=…)`, so no test calls the live service.

World Bank World Development Indicators are licensed under the Creative Commons Attribution 4.0 International license (CC BY 4.0). These copies keep the API's own country names and values. Attribute the World Bank as the source. Do not present a figure as a value for an administrative area.

## Population, total (`SP.POP.TOTL`)

Recorded on 2026-12-10 with:

```
https://api.worldbank.org/v2/country/<ISO3>/indicator/SP.POP.TOTL?format=json&mrnev=1
```

The indicator is the population of the country, not of a province or other administrative area. The API reported `lastupdated` of 2026-11-11.

| File | Country | Year | Value |
|---|---|---|---|
| `SP.POP.TOTL_THA.json` | Thailand | 2025 | 71619863 |
| `SP.POP.TOTL_LAO.json` | Lao PDR | 2025 | 7873046 |
| `SP.POP.TOTL_KHM.json` | Cambodia | 2025 | 17847982 |
| `SP.POP.TOTL_VNM.json` | Viet Nam | 2025 | 101598527 |
| `SP.POP.TOTL_IDN.json` | Indonesia | 2025 | 285721236 |
| `SP.POP.TOTL_KEN.json` | Kenya | 2025 | 57532493 |
| `SP.POP.TOTL_PER.json` | Peru | 2025 | 34576665 |

## Cereal yield (`AG.YLD.CREL.KG`)

Recorded on 2026-12-11 with:

```
https://api.worldbank.org/v2/country/<ISO3>/indicator/AG.YLD.CREL.KG?format=json&mrnev=1
```

The indicator is cereal yield for the whole country, in kilograms per hectare. It is not the yield of one crop, and not the yield of a province. The API reported `lastupdated` of 2026-11-11. Cambodia's value is a whole number; the others have one decimal place.

| File | Country | Year | Value (kg per hectare) |
|---|---|---|---|
| `AG.YLD.CREL.KG_THA.json` | Thailand | 2024 | 3084.8 |
| `AG.YLD.CREL.KG_LAO.json` | Lao PDR | 2024 | 4196.4 |
| `AG.YLD.CREL.KG_KHM.json` | Cambodia | 2024 | 3778 |
| `AG.YLD.CREL.KG_VNM.json` | Viet Nam | 2024 | 6037.8 |
| `AG.YLD.CREL.KG_IDN.json` | Indonesia | 2024 | 5421.4 |
| `AG.YLD.CREL.KG_KEN.json` | Kenya | 2024 | 1693.1 |
| `AG.YLD.CREL.KG_PER.json` | Peru | 2024 | 4850.9 |
