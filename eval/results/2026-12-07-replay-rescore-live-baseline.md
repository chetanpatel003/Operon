> NOT TRUSTWORTHY: made with the replay bug fixed in 3e2195c (a reply skipped after every step found without the model), which undercounts success. Rescore again before using it.

# Guide eval: replay rescore-live-baseline

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 23% (7/30) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 457.0 ms, p95 465.0 ms | met |
| Cheap (model calls per step) | <= 3 calls/step | 1.4 | met |

Credits: 0.0 in total, 0.0 a task. Cost per task: none reported. Tokens per task: {'input': 6772, 'output': 64}. Clicks per task: 1.1. Confirm cards answered: 0. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'fingerprint': 4, 'model': 63, 'name': 6}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| replay | 63 | 30 | 7 |

| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|---|
| ss-dark | 1 |  | wrong_target | 1 | 1 |  | 0 | 10 |  |
| ss-light | 1 | yes | wrong_target | 1 | 1 |  | 0 | 2 |  |
| ss-purple | 1 |  | ok | 2 | 2 |  | 1 | 1 |  |
| ss-scrollbars | 1 |  | ok | 3 | 3 |  | 1 | 4 |  |
| ss-click-jump | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-dark-red | 2 |  | ok | 3 | 3 |  | 2 | 4 |  |
| bf-name | 1 |  | wrong_target | 2 | 2 |  | 1 | 6 |  |
| bf-email | 1 |  | wrong_target | 2 | 2 |  | 1 | 5 |  |
| bf-size | 2 |  | wrong_target | 4 | 4 |  | 2 | 4 |  |
| bf-updates | 1 |  | wrong_target | 1 | 1 |  | 0 | 3 |  |
| bf-submit | 1 | yes | incomplete | 3 | 3 |  | 1 | 2 | replies ran out |
| bf-name-email | 2 |  | wrong_target | 3 | 3 |  | 2 | 5 |  |
| bf-new-tab | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| fi-new-folder | 2 | yes | stalled | 5 | 3 |  | 2 | 3 |  |
| fi-search | 1 |  | ok | 4 | 2 |  | 3 | 4 |  |
| fi-list-view | 2 |  | wrong_target | 2 | 1 |  | 0 | 3 |  |
| fi-group-kind | 3 |  | final_state | 4 | 1 |  | 3 | 4 |  |
| fi-new-window | 2 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
| fi-path-bar | 2 |  | incomplete | 4 | 3 |  | 2 | 3 | replies ran out |
| sp-chart | 3 |  | incomplete | 3 | 3 |  | 1 | 7 | replies ran out |
| sp-caption | 1 | yes | incomplete | 3 | 2 |  | 1 | 5 | replies ran out |
| sp-alt-rows | 1 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
| sp-cell-tab | 1 |  | wrong_target | 1 | 1 |  | 0 | 4 |  |
| sp-text-box | 2 |  | incomplete | 3 | 3 |  | 1 | 4 | replies ran out |
| sp-title-off | 1 |  | incomplete | 3 | 3 |  | 1 | 5 | replies ran out |
| dl-dont-save | 1 | yes | wrong_target | 1 | 1 |  | 0 | 4 |  |
| dl-keep-editing | 1 |  | ok | 2 | 2 |  | 1 | 3 |  |
| dl-save-named | 2 |  | incomplete | 5 | 4 |  | 3 | 4 | replies ran out |
| dl-save-desktop | 3 |  | wrong_target | 3 | 2 |  | 2 | 4 |  |
| dl-discard | 1 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
