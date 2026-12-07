> NOT TRUSTWORTHY: made with the replay bug fixed in 3e2195c (a reply skipped after every step found without the model), which undercounts success. Rescore again before using it.

# Guide eval: replay rescore-live-gemini-flash-lite

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 40% (12/30) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 458.0 ms, p95 469.0 ms | met |
| Cheap (model calls per step) | <= 3 calls/step | 1.67 | met |

Credits: 0.0 in total, 0.0 a task. Cost per task: none reported. Tokens per task: {'input': 7460, 'output': 98}. Clicks per task: 1.37. Confirm cards answered: 0. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'fingerprint': 5, 'model': 70, 'name': 5}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| replay | 70 | 30 | 12 |

| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|---|
| ss-dark | 1 |  | ok | 2 | 2 |  | 1 | 11 |  |
| ss-light | 1 | yes | ok | 2 | 2 |  | 1 | 4 |  |
| ss-purple | 1 |  | ok | 2 | 2 |  | 1 | 5 |  |
| ss-scrollbars | 1 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
| ss-click-jump | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| ss-dark-red | 2 |  | incomplete | 4 | 3 |  | 2 | 3 | replies ran out |
| bf-name | 1 |  | wrong_target | 2 | 2 |  | 1 | 5 |  |
| bf-email | 1 |  | ok | 4 | 2 |  | 3 | 4 |  |
| bf-size | 2 |  | final_state | 4 | 2 |  | 3 | 6 |  |
| bf-updates | 1 |  | incomplete | 4 | 4 |  | 2 | 5 | replies ran out |
| bf-submit | 1 | yes | incomplete | 4 | 4 |  | 2 | 6 | replies ran out |
| bf-name-email | 2 |  | incomplete | 4 | 4 |  | 2 | 5 | replies ran out |
| bf-new-tab | 1 |  | wrong_target | 2 | 2 |  | 1 | 7 |  |
| fi-new-folder | 2 | yes | ok | 4 | 2 |  | 2 | 4 |  |
| fi-search | 1 |  | missed_target | 4 | 3 |  | 2 | 4 |  |
| fi-list-view | 2 |  | final_state | 2 | 2 |  | 0 | 3 |  |
| fi-group-kind | 2 |  | final_state | 2 | 2 |  | 0 | 5 |  |
| fi-new-window | 2 |  | incomplete | 4 | 3 |  | 2 | 4 | replies ran out |
| fi-path-bar | 2 |  | incomplete | 4 | 3 |  | 2 | 5 | replies ran out |
| sp-chart | 2 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
| sp-caption | 1 | yes | ok | 3 | 2 |  | 2 | 5 |  |
| sp-alt-rows | 1 |  | wrong_target | 1 | 1 |  | 0 | 5 |  |
| sp-cell-tab | 1 |  | ok | 2 | 2 |  | 1 | 4 |  |
| sp-text-box | 1 |  | wrong_target | 2 | 2 |  | 1 | 6 |  |
| sp-title-off | 1 |  | ok | 2 | 2 |  | 1 | 6 |  |
| dl-dont-save | 1 | yes | wrong_target | 1 | 1 |  | 0 | 4 |  |
| dl-keep-editing | 1 |  | ok | 2 | 2 |  | 1 | 3 |  |
| dl-save-named | 2 |  | incomplete | 4 | 4 |  | 2 | 5 | replies ran out |
| dl-save-desktop | 3 |  | ok | 5 | 4 |  | 4 | 5 |  |
| dl-discard | 1 |  | ok | 2 | 2 |  | 1 | 6 |  |
