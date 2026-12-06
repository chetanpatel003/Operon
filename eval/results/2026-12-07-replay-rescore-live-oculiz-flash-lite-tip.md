> NOT TRUSTWORTHY: made with the replay bug fixed in 3e2195c (a reply skipped after every step found without the model), which undercounts success. Rescore again before using it.

# Guide eval: replay rescore-live-oculiz-flash-lite-tip

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 73% (22/30) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 458.0 ms, p95 486.0 ms | met |
| Cheap (model calls per step) | <= 3 calls/step | 1.67 | met |

Credits: 0.0 in total, 0.0 a task. Cost per task: none reported. Tokens per task: {'input': 7466, 'output': 61}. Clicks per task: 1.57. Confirm cards answered: 1. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'fingerprint': 2, 'model': 70, 'name': 9}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| replay | 70 | 30 | 22 |

| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|---|
| ss-dark | 1 |  | ok | 2 | 2 |  | 1 | 10 |  |
| ss-light | 1 | yes | ok | 2 | 2 |  | 1 | 4 |  |
| ss-purple | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-scrollbars | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-click-jump | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| ss-dark-red | 2 |  | ok | 3 | 2 |  | 2 | 4 |  |
| bf-name | 1 |  | wrong_target | 2 | 2 |  | 1 | 5 |  |
| bf-email | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| bf-size | 2 |  | ok | 2 | 2 |  | 2 | 5 |  |
| bf-updates | 1 |  | ok | 2 | 2 |  | 2 | 4 |  |
| bf-submit | 1 | yes | incomplete | 6 | 6 |  | 4 | 5 | replies ran out |
| bf-name-email | 2 |  | ok | 3 | 3 |  | 2 | 5 |  |
| bf-new-tab | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| fi-new-folder | 2 | yes | incomplete | 5 | 3 |  | 2 | 4 | replies ran out |
| fi-search | 1 |  | ok | 4 | 2 |  | 3 | 4 |  |
| fi-list-view | 2 |  | incomplete | 4 | 3 |  | 2 | 4 | replies ran out |
| fi-group-kind | 2 |  | incomplete | 4 | 3 |  | 2 | 4 | replies ran out |
| fi-new-window | 2 |  | ok | 3 | 2 |  | 2 | 5 |  |
| fi-path-bar | 2 |  | incomplete | 4 | 3 |  | 2 | 5 | replies ran out |
| sp-chart | 2 |  | ok | 3 | 2 |  | 2 | 4 |  |
| sp-caption | 1 | yes | ok | 2 | 2 |  | 1 | 4 |  |
| sp-alt-rows | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| sp-cell-tab | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| sp-text-box | 1 |  | ok | 2 | 2 |  | 1 | 3 |  |
| sp-title-off | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| dl-dont-save | 1 | yes | ok | 2 | 2 |  | 1 | 5 |  |
| dl-keep-editing | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| dl-save-named | 2 |  | incomplete | 5 | 4 |  | 3 | 4 | replies ran out |
| dl-save-desktop | 3 |  | wrong_target | 2 | 1 |  | 1 | 5 |  |
| dl-discard | 1 |  | ok | 2 | 2 |  | 1 | 6 |  |
