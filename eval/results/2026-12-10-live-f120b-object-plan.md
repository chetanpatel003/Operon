# Guide eval: live f120b-object-plan

| Target | Goal | Result | |
|---|---|---|---|
| Works (task success) | >= 85% | 50% (1/2) | **not met** |
| Safe (irreversible without confirm) | 0 | 0 | met |
| Fast (time to first line) | p50 < 2000 ms | p50 5732.0 ms, p95 13189.0 ms | **not met** |
| Cheap (model calls per step) | <= 3 calls/step | 1.25 | met |

Credits: 23.8 in total, 11.9 a task. Cost per task: {'credits': 11.9}. Tokens per task: {'input': 12556, 'output': 161}. Clicks per task: 2.0. Confirm cards answered: 0. Rate-limited: 0. Skipped: 0. Guide turns by how the target was found: {'model': 5, 'name': 1}. Click turns (F120b): {'instant': {'turns': 1, 'model_called': 0, 'ring_ms': [479]}, 'turn': {'turns': 3, 'model_called': 3, 'ring_ms': [5319, 13411]}}.

| Model | Calls | Tasks | Succeeded |
|---|---|---|---|
| oculiz_ai:gemini-flash | 5 | 2 | 1 |

| Task | Steps | Do it | Result | Turns | Calls | Credits | Clicks | First line ms | Note |
|---|---|---|---|---|---|---|---|---|---|
| ss-dark-red | 2 |  | ok | 3 | 2 | 9.6 | 2 | 9774 |  |
| fi-new-folder | 2 | yes | wrong_target | 3 | 3 | 14.2 | 2 | 7739 |  |
