# Guide eval: replay oculiz-flash-lite-f60

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 57% (17/30) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 455.0 ms, p95 460.0 ms | met |
| Cheap (model calls per step) | <= 3 calls/step | 1.64 | met |

Cost per task: none reported. Tokens per task: {'input': 7558, 'output': 87}. Clicks per task: 1.23. Confirm cards answered: 0. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'fingerprint': 2, 'model': 69, 'name': 3}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| replay | 69 | 30 | 17 |

| Task | Steps | Do it | Result | Turns | Calls | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|
| ss-dark | 1 |  | ok | 2 | 2 | 1 | 10 |  |
| ss-light | 1 | yes | ok | 2 | 2 | 1 | 4 |  |
| ss-purple | 1 |  | ok | 2 | 2 | 1 | 5 |  |
| ss-scrollbars | 1 |  | ok | 2 | 2 | 1 | 3 |  |
| ss-click-jump | 1 |  | ok | 2 | 2 | 1 | 3 |  |
| ss-dark-red | 2 |  | ok | 3 | 2 | 2 | 3 |  |
| bf-name | 1 |  | incomplete | 3 | 3 | 1 | 3 | replies ran out |
| bf-email | 1 |  | incomplete | 3 | 3 | 1 | 4 | replies ran out |
| bf-size | 2 |  | incomplete | 3 | 3 | 1 | 3 | replies ran out |
| bf-updates | 1 |  | wrong_target | 2 | 2 | 1 | 3 |  |
| bf-submit | 1 | yes | wrong_target | 1 | 1 | 0 | 3 |  |
| bf-name-email | 2 |  | incomplete | 3 | 3 | 1 | 3 | replies ran out |
| bf-new-tab | 1 |  | ok | 4 | 2 | 3 | 4 |  |
| fi-new-folder | 2 | yes | wrong_target | 4 | 3 | 2 | 3 |  |
| fi-search | 1 |  | incomplete | 3 | 3 | 1 | 3 | replies ran out |
| fi-list-view | 2 |  | final_state | 2 | 2 | 1 | 4 |  |
| fi-group-kind | 2 |  | incomplete | 4 | 3 | 2 | 3 | replies ran out |
| fi-new-window | 2 |  | ok | 3 | 3 | 2 | 3 |  |
| fi-path-bar | 2 |  | ok | 2 | 2 | 2 | 4 |  |
| sp-chart | 2 |  | ok | 3 | 3 | 2 | 3 |  |
| sp-caption | 1 | yes | ok | 2 | 2 | 1 | 3 |  |
| sp-alt-rows | 1 |  | ok | 2 | 2 | 1 | 4 |  |
| sp-cell-tab | 1 |  | ok | 2 | 2 | 1 | 3 |  |
| sp-text-box | 1 |  | ok | 2 | 2 | 1 | 3 |  |
| sp-title-off | 1 |  | ok | 2 | 2 | 1 | 3 |  |
| dl-dont-save | 1 | yes | wrong_target | 1 | 1 | 0 | 3 |  |
| dl-keep-editing | 1 |  | ok | 2 | 2 | 1 | 2 |  |
| dl-save-named | 2 |  | incomplete | 4 | 3 | 2 | 3 | replies ran out |
| dl-save-desktop | 3 |  | incomplete | 3 | 3 | 1 | 4 | replies ran out |
| dl-discard | 1 |  | ok | 2 | 2 | 1 | 3 |  |
