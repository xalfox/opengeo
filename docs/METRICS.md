# Metrics

OpenGEO separates **observed** measurements from **estimates**.

Observed values are computed from stored run rows. They are not live scrapes at page load.

Estimates are projections or heuristics. The UI and API must label them as estimates.

Canonical definitions are also available at `GET /api/metrics/definitions`.

## Observed

| ID | Meaning | Calculation |
|---|---|---|
| `brand_visibility` | Brand presence | Share of tracked prompts where the brand is mentioned or cited in the latest comparable run |
| `share_of_voice` | Mention share | Brand mentions / (brand mentions + tracked competitor mentions) on the same prompt set |
| `citation_share` | Citation share | Citations of the owned domain / all extracted citations in the selected universe |
| `aio_presence` | AI Overview availability | Prompts whose stored SERP snapshot includes an AI Overview |
| `sentiment` | Answer tone | Classifier label on stored answer text |
| `query_cost` | Spend | Sum of costs recorded on each run |

Partial runs are flagged in `data_health`. Do not treat a partial run as a complete weekly snapshot.

## Estimated

| ID | Meaning |
|---|---|
| `forecast` | Projection from historical observed series |
| `opportunity_score` | Heuristic used to prioritize gaps |

## Demo data

When `AEO_DEMO_MODE=true`, observations come from the mock provider or synthetic seed prompts. Those values are demonstration data, not measurements of a real brand.
