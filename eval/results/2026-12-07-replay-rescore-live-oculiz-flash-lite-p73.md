# Guide eval: replay rescore-p74

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 80% (24/30) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 457.0 ms, p95 485.0 ms | met |
| Cheap (model calls per step) | <= 3 calls/step | 1.57 | met |

Credits: 0.0 in total, 0.0 a task. Cost per task: none reported. Tokens per task: {'input': 7130, 'output': 95}. Clicks per task: 1.6. Confirm cards answered: 1. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'fingerprint': 2, 'model': 66, 'name': 11}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| replay | 66 | 30 | 24 |

| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|---|
| ss-dark | 1 |  | ok | 2 | 2 |  | 1 | 12 |  |
| ss-light | 1 | yes | ok | 2 | 2 |  | 1 | 4 |  |
| ss-purple | 1 |  | incomplete | 3 | 3 |  | 1 | 4 | replies ran out |
| ss-scrollbars | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-click-jump | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-dark-red | 2 |  | ok | 3 | 2 |  | 2 | 5 |  |
| bf-name | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| bf-email | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| bf-size | 2 |  | ok | 2 | 2 |  | 2 | 5 |  |
| bf-updates | 1 |  | ok | 2 | 2 |  | 2 | 3 |  |
| bf-submit | 1 | yes | incomplete | 7 | 6 |  | 5 | 4 | replies ran out |
| bf-name-email | 2 |  | ok | 3 | 3 |  | 2 | 5 |  |
| bf-new-tab | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| fi-new-folder | 2 | yes | ok | 4 | 2 |  | 2 | 2 |  |
| fi-search | 1 |  | ok | 4 | 2 |  | 3 | 3 |  |
| fi-list-view | 2 |  | ok | 3 | 2 |  | 2 | 5 |  |
| fi-group-kind | 2 |  | ok | 3 | 2 |  | 2 | 4 |  |
| fi-new-window | 2 |  | ok | 3 | 2 |  | 2 | 4 |  |
| fi-path-bar | 2 |  | ok | 3 | 2 |  | 2 | 4 |  |
| sp-chart | 2 |  | wrong_target | 1 | 1 |  | 0 | 4 |  |
| sp-caption | 1 | yes | ok | 2 | 2 |  | 1 | 3 |  |
| sp-alt-rows | 1 |  | ok | 3 | 2 |  | 2 | 5 |  |
| sp-cell-tab | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| sp-text-box | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| sp-title-off | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| dl-dont-save | 1 | yes | wrong_target | 1 | 1 |  | 0 | 3 |  |
| dl-keep-editing | 1 |  | ok | 2 | 2 |  | 1 | 3 |  |
| dl-save-named | 2 |  | ok | 3 | 2 |  | 2 | 3 |  |
| dl-save-desktop | 3 |  | incomplete | 6 | 3 |  | 4 | 4 | replies ran out |
| dl-discard | 1 |  | incomplete | 3 | 3 |  | 1 | 4 | replies ran out |
