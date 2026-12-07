# Guide eval: live oculiz-flash-lite-tip

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 62% (8/13) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 2396.0 ms, p95 3997.0 ms | **not met** |
| Cheap (model calls per step) | <= 3 calls/step | 1.27 | met |

Cost per task: {'credits': 4.830769}. Tokens per task: {'input': 10463, 'output': 128}. Clicks per task: 1.62. Confirm cards answered: 0. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'model': 28, 'name': 4}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| oculiz_ai:gemini-flash-lite | 28 | 13 | 8 |

| Task | Steps | Do it | Result | Turns | Calls | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|
| bf-name | 1 |  | wrong_target | 2 | 2 | 1 | 2954 |  |
| bf-email | 1 |  | ok | 2 | 2 | 1 | 1806 |  |
| bf-size | 2 |  | ok | 2 | 2 | 2 | 3174 |  |
| bf-updates | 1 |  | ok | 2 | 2 | 2 | 2194 |  |
| bf-submit | 1 | yes | budget | 4 | 4 | 3 | 1742 |  |
| bf-name-email | 2 |  | ok | 3 | 3 | 2 | 2212 |  |
| fi-new-folder | 2 | yes | ok | 4 | 2 | 2 | 2621 |  |
| fi-search | 1 |  | wrong_target | 2 | 2 | 1 | 2376 |  |
| fi-list-view | 2 |  | ok | 3 | 2 | 2 | 2396 |  |
| fi-group-kind | 2 |  | ok | 3 | 2 | 2 | 1598 |  |
| fi-path-bar | 2 |  | ok | 3 | 2 | 2 | 2226 |  |
| dl-save-named | 2 |  | wrong_target | 2 | 2 | 1 | 1859 |  |
| dl-save-desktop | 3 |  | wrong_target | 1 | 1 | 0 | 2132 |  |
