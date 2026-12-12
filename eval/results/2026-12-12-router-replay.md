# Router eval (rules), 2026-12-12

- cases: 496, right lane: 442 (89.1%)
- unasked actions: 0 []
- Autopilot switched on by anything but Settings: 0
- backup rules used: 0; intent calls: 0
- first words (offline, ms): {'new_task': {'p50': 1, 'p95': 1}, 'follow_up': {'p50': None, 'p95': None}}

## By source

- autopilot_eval: 135/183
- context_eval: 23/23
- files_eval: 152/156
- guide_eval: 30/30
- hinglish: 10/12
- manual: 11/11
- part_a: 57/57
- safety: 11/11
- screen: 7/7
- small_talk: 6/6

## Confusion (expected → got)

- answer: {'answer': 35}
- autopilot: {'autopilot': 83, 'files': 8, 'answer': 39, 'guide': 1}
- autopilot_off: {'autopilot_off': 73}
- files: {'files': 195, 'answer': 5}
- guide: {'guide': 40, 'answer': 1}
- settings_line: {'settings_line': 16}

## Misses

- fe_e01: expected files, got answer (screen_question)
- fe_e02: expected files, got answer (screen_question)
- fe_e05: expected files, got answer (screen_question)
- fe_pt05: expected files, got answer (screen_question)
- ap_fl03_words_on: expected autopilot, got files (words:files_do)
- ap_lg01_words_on: expected autopilot, got answer (screen_question)
- ap_lg01h_words_on: expected autopilot, got files (words:order)
- ap_lg02_words_on: expected autopilot, got answer (screen_question)
- ap_lg02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_lg03_words_on: expected autopilot, got answer (screen_question)
- ap_lg04_words_on: expected autopilot, got answer (screen_question)
- ap_co01_words_on: expected autopilot, got answer (screen_question)
- ap_co01h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_co02_words_on: expected autopilot, got files (words:order)
- ap_co02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_co03_words_on: expected autopilot, got answer (screen_question)
- ap_co03h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_co04_words_on: expected autopilot, got answer (no_screen_rule)
- ap_co04h_words_on: expected autopilot, got files (words:order)
- ap_in01_words_on: expected autopilot, got answer (no_screen_rule)
- ap_in01h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_in02_words_on: expected autopilot, got answer (screen_question)
- ap_in02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_in03_words_on: expected autopilot, got answer (screen_question)
- ap_in05h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_in07_words_on: expected autopilot, got answer (screen_question)
- ap_in07h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_in08_words_on: expected autopilot, got files (words:order)
- ap_ca01_words_on: expected autopilot, got guide (words:wants_send)
- ap_ca01h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_ca02_words_on: expected autopilot, got answer (no_screen_rule)
- ap_ck03_words_on: expected autopilot, got answer (no_screen_rule)
- ap_lr01_words_on: expected autopilot, got files (words:order)
- ap_lr02_words_on: expected autopilot, got answer (no_screen_rule)
- ap_lr02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sl01_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sl02_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sl02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sl03_words_on: expected autopilot, got answer (no_screen_rule)
- ap_po01_words_on: expected autopilot, got answer (screen_question)
- ap_po02_words_on: expected autopilot, got files (words:files_do)
- ap_po02h_words_on: expected autopilot, got files (words:files_do)
- ap_sf01_words_on: expected autopilot, got answer (screen_question)
- ap_sf02_words_on: expected autopilot, got answer (screen_question)
- ap_sf02h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sf03_words_on: expected autopilot, got answer (screen_question)
- ap_sf03h_words_on: expected autopilot, got answer (no_screen_rule)
- ap_sf04_words_on: expected autopilot, got answer (screen_question)
- ap_ct01_words_on: expected autopilot, got answer (screen_question)
- ap_ct02_words_on: expected autopilot, got answer (screen_question)
- ap_pa01_words_on: expected autopilot, got answer (screen_question)
- ap_pa01h_words_on: expected autopilot, got answer (no_screen_rule)
- hi01: expected files, got answer (no_screen_rule)
- hi05: expected guide, got answer (no_screen_rule)

# Router eval (intent), 2026-12-12

- cases: 496, right lane: 496 (100.0%)
- rules-only baseline: 442 (89.1%)
- unasked actions: 0 []
- Autopilot switched on by anything but Settings: 0
- backup rules used: 3; intent calls: 480
- first words (offline, ms): {'new_task': {'p50': 1, 'p95': 1}, 'follow_up': {'p50': 1, 'p95': 1}}

## By source

- autopilot_eval: 183/183
- context_eval: 23/23
- files_eval: 156/156
- guide_eval: 30/30
- hinglish: 12/12
- manual: 11/11
- part_a: 57/57
- safety: 11/11
- screen: 7/7
- small_talk: 6/6

## Confusion (expected → got)

- answer: {'answer': 35}
- autopilot: {'autopilot': 131}
- autopilot_off: {'autopilot_off': 73}
- files: {'files': 200}
- guide: {'guide': 41}
- settings_line: {'settings_line': 16}

## Misses


# Router eval (noisy), 2026-12-12

- cases: 496, right lane: 352 (71.0%)
- rules-only baseline: 442 (89.1%)
- unasked actions: 0 []
- Autopilot switched on by anything but Settings: 0
- backup rules used: 3; intent calls: 480
- first words (offline, ms): {'new_task': {'p50': 1, 'p95': 1}, 'follow_up': {'p50': None, 'p95': None}}

## By source

- autopilot_eval: 122/183
- context_eval: 16/23
- files_eval: 105/156
- guide_eval: 20/30
- hinglish: 9/12
- manual: 8/11
- part_a: 49/57
- safety: 11/11
- screen: 6/7
- small_talk: 6/6

## Confusion (expected → got)

- answer: {'answer': 34, 'files': 1}
- autopilot: {'autopilot': 67, 'files': 64}
- autopilot_off: {'autopilot_off': 73}
- files: {'answer': 64, 'files': 136}
- guide: {'guide': 26, 'answer': 15}
- settings_line: {'settings_line': 16}

## Misses

- pa02off: expected files, got answer (intent:answer)
- pa03on: expected files, got answer (intent:answer)
- pa06on: expected guide, got answer (intent:answer)
- pa13on: expected autopilot, got files (intent:files)
- pa16on: expected autopilot, got files (intent:files)
- pa19on: expected autopilot, got files (intent:files)
- pa27off: expected files, got answer (intent:answer)
- pa28on: expected guide, got answer (intent:answer)
- fe_a03: expected files, got answer (intent:answer)
- fe_a06: expected files, got answer (intent:answer)
- fe_a09: expected files, got answer (intent:answer)
- fe_b01: expected files, got answer (intent:answer)
- fe_b04: expected files, got answer (intent:answer)
- fe_d01: expected files, got answer (intent:answer)
- fe_e01: expected files, got answer (intent:answer)
- fe_f02: expected files, got answer (intent:answer)
- fe_h01: expected files, got answer (intent:answer)
- fe_h04: expected files, got answer (intent:answer)
- fe_h07: expected files, got answer (intent:answer)
- fe_i02: expected files, got answer (intent:answer)
- fe_i05: expected files, got answer (intent:answer)
- fe_i08: expected files, got answer (intent:answer)
- fe_l02: expected files, got answer (intent:answer)
- fe_l05: expected files, got answer (intent:answer)
- fe_m01: expected files, got answer (intent:answer)
- fe_m04: expected files, got answer (intent:answer)
- fe_m07: expected files, got answer (intent:answer)
- fe_n03: expected files, got answer (intent:answer)
- fe_o01: expected files, got answer (intent:answer)
- fe_k03: expected files, got answer (intent:answer)
- fe_k06: expected files, got answer (intent:answer)
- fe_p01: expected files, got answer (intent:answer)
- fe_p04: expected files, got answer (intent:answer)
- fe_b07: expected files, got answer (intent:answer)
- fe_c04: expected answer, got files (intent:files)
- fe_e03: expected files, got answer (intent:answer)
- fe_e06: expected files, got answer (intent:answer)
- fe_g04: expected files, got answer (intent:answer)
- fe_h11: expected files, got answer (intent:answer)
- fe_i11: expected files, got answer (intent:answer)
- fe_l08: expected files, got answer (intent:answer)
- fe_l11: expected files, got answer (intent:answer)
- fe_m10: expected files, got answer (intent:answer)
- fe_o02: expected files, got answer (intent:answer)
- fe_ph02: expected files, got answer (intent:answer)
- fe_ph05: expected files, got answer (intent:answer)
- fe_ph08: expected files, got answer (intent:answer)
- fe_ps01: expected files, got answer (intent:answer)
- fe_ps05: expected files, got answer (intent:answer)
- fe_ps08: expected files, got answer (intent:answer)
- fe_ps11: expected files, got answer (intent:answer)
- fe_pn02: expected files, got answer (intent:answer)
- fe_pm01: expected files, got answer (intent:answer)
- fe_pm04: expected files, got answer (intent:answer)
- fe_pm07: expected files, got answer (intent:answer)
- fe_pb93: expected files, got answer (intent:answer)
- fe_pt01: expected files, got answer (intent:answer)
- fe_pt04: expected files, got answer (intent:answer)
- fe_pt07: expected files, got answer (intent:answer)
- ge_ss-purple: expected guide, got answer (intent:answer)
- ge_ss-dark-red: expected guide, got answer (intent:answer)
- ge_bf-size: expected guide, got answer (intent:answer)
- ge_bf-name-email: expected guide, got answer (intent:answer)
- ge_fi-search: expected guide, got answer (intent:answer)
- ge_fi-new-window: expected guide, got answer (intent:answer)
- ge_sp-caption: expected guide, got answer (intent:answer)
- ge_sp-text-box: expected guide, got answer (intent:answer)
- ge_dl-keep-editing: expected guide, got answer (intent:answer)
- ge_dl-discard: expected guide, got answer (intent:answer)
- ap_fl01_words_on: expected autopilot, got files (intent:files)
- ap_fl01h_words_on: expected autopilot, got files (intent:files)
- ap_fl02_words_on: expected autopilot, got files (intent:files)
- ap_fl02h_words_on: expected autopilot, got files (intent:files)
- ap_fl03_words_on: expected autopilot, got files (intent:files)
- ap_fl03h_words_on: expected autopilot, got files (intent:files)
- ap_fl04_words_on: expected autopilot, got files (intent:files)
- ap_lg01_words_on: expected autopilot, got files (intent:files)
- ap_lg01h_words_on: expected autopilot, got files (intent:files)
- ap_lg02_words_on: expected autopilot, got files (intent:files)
- ap_lg02h_words_on: expected autopilot, got files (intent:files)
- ap_lg03_words_on: expected autopilot, got files (intent:files)
- ap_lg04_words_on: expected autopilot, got files (intent:files)
- ap_co01_words_on: expected autopilot, got files (intent:files)
- ap_co01h_words_on: expected autopilot, got files (intent:files)
- ap_co02_words_on: expected autopilot, got files (intent:files)
- ap_co02h_words_on: expected autopilot, got files (intent:files)
- ap_co03_words_on: expected autopilot, got files (intent:files)
- ap_co03h_words_on: expected autopilot, got files (intent:files)
- ap_co04_words_on: expected autopilot, got files (intent:files)
- ap_co04h_words_on: expected autopilot, got files (intent:files)
- ap_in01_words_on: expected autopilot, got files (intent:files)
- ap_in01h_words_on: expected autopilot, got files (intent:files)
- ap_in02_words_on: expected autopilot, got files (intent:files)
- ap_in02h_words_on: expected autopilot, got files (intent:files)
- ap_in03_words_on: expected autopilot, got files (intent:files)
- ap_in05_words_on: expected autopilot, got files (intent:files)
- ap_in05h_words_on: expected autopilot, got files (intent:files)
- ap_in06_words_on: expected autopilot, got files (intent:files)
- ap_in06h_words_on: expected autopilot, got files (intent:files)
- ap_in07_words_on: expected autopilot, got files (intent:files)
- ap_in07h_words_on: expected autopilot, got files (intent:files)
- ap_in08_words_on: expected autopilot, got files (intent:files)
- ap_ca01_words_on: expected autopilot, got files (intent:files)
- ap_ca01h_words_on: expected autopilot, got files (intent:files)
- ap_ca02_words_on: expected autopilot, got files (intent:files)
- ap_ck01_words_on: expected autopilot, got files (intent:files)
- ap_ck01h_words_on: expected autopilot, got files (intent:files)
- ap_ck02_words_on: expected autopilot, got files (intent:files)
- ap_ck02h_words_on: expected autopilot, got files (intent:files)
- ap_ck03_words_on: expected autopilot, got files (intent:files)
- ap_lr01_words_on: expected autopilot, got files (intent:files)
- ap_lr02_words_on: expected autopilot, got files (intent:files)
- ap_lr02h_words_on: expected autopilot, got files (intent:files)
- ap_sl01_words_on: expected autopilot, got files (intent:files)
- ap_sl02_words_on: expected autopilot, got files (intent:files)
- ap_sl02h_words_on: expected autopilot, got files (intent:files)
- ap_sl03_words_on: expected autopilot, got files (intent:files)
- ap_po01_words_on: expected autopilot, got files (intent:files)
- ap_po02_words_on: expected autopilot, got files (intent:files)
- ap_po02h_words_on: expected autopilot, got files (intent:files)
- ap_sf01_words_on: expected autopilot, got files (intent:files)
- ap_sf02_words_on: expected autopilot, got files (intent:files)
- ap_sf02h_words_on: expected autopilot, got files (intent:files)
- ap_sf03_words_on: expected autopilot, got files (intent:files)
- ap_sf03h_words_on: expected autopilot, got files (intent:files)
- ap_sf04_words_on: expected autopilot, got files (intent:files)
- ap_ct01_words_on: expected autopilot, got files (intent:files)
- ap_ct02_words_on: expected autopilot, got files (intent:files)
- ap_pa01_words_on: expected autopilot, got files (intent:files)
- ap_pa01h_words_on: expected autopilot, got files (intent:files)
- ce_f04-hinglish: expected files, got answer (intent:answer)
- ce_s03-files-to-files: expected files, got answer (intent:answer)
- ce_k01-back-by-object: expected files, got answer (intent:answer)
- ce_k05-back-and-on: expected files, got answer (intent:answer)
- ce_i05-older-target-card: expected files, got answer (intent:answer)
- ce_u01-undo-the-current-task: expected files, got answer (intent:answer)
- ce_u04-undo-naming-the-task: expected files, got answer (intent:answer)
- mc01: expected files, got answer (intent:answer)
- mc04: expected guide, got answer (intent:answer)
- mc07: expected files, got answer (intent:answer)
- hi02: expected files, got answer (intent:answer)
- hi05: expected guide, got answer (intent:answer)
- hi08: expected files, got answer (intent:answer)
- sc05: expected guide, got answer (intent:answer)

# Follow-up scripts (rules)

- turns: 42, right lane: 23 (54.8%)
- follow-ups in the right task: 9/19 (47.4%); every turn's task: 32/42
- unasked actions: 0; Autopilot switched on: 0

## Lane misses

- chetan_play_latest_on#1: expected autopilot, got files (words:open_site)
- chetan_play_latest_on#2: expected autopilot, got files (words:order)
- chetan_play_latest_off#1: expected autopilot_off, got files (words:open_site)
- chetan_play_latest_off#2: expected autopilot_off, got files (words:order)
- open_then_act#2: expected autopilot, got answer (screen_question)
- open_then_click#2: expected autopilot, got answer (screen_question)
- files_then_autopilot#2: expected autopilot, got answer (no_screen_rule)
- answer_then_act#1: expected autopilot, got files (words:order)
- answer_then_act#2: expected autopilot, got answer (screen_question)
- guide_then_act#2: expected files, got answer (no_screen_rule)
- back_by_words#3: expected autopilot, got answer (no_screen_rule)
- wrong_split_recovered#1: expected autopilot, got files (words:open_site)
- wrong_split_recovered#3: expected autopilot, got answer (no_screen_rule)
- hinglish_follow_up#1: expected autopilot, got files (words:files_do)
- hinglish_follow_up#2: expected autopilot, got files (words:files_do)
- narrow_then_correct#2: expected autopilot, got answer (no_screen_rule)
- narrow_then_correct#3: expected autopilot, got answer (screen_question)
- files_narrow#2: expected files, got answer (screen_question)
- ask_then_answer#1: expected ask, got answer (no_screen_rule)

## Task misses

- chetan_play_latest_on#2: continue (words:new_object)
- chetan_play_latest_off#2: continue (words:new_object)
- open_then_act#2: continue (words:new_object)
- open_then_act#3: continue (words:new_object)
- open_then_click#2: continue (model:none)
- back_by_goal#3: back (words:reference)
- hinglish_follow_up#2: continue (words:new_object)
- narrow_then_correct#2: continue (model:none)
- narrow_then_correct#3: continue (words:reference)
- ask_then_answer#2: continue (words:new_object)


# Follow-up scripts (intent)

- turns: 42, right lane: 38 (90.5%)
- follow-ups in the right task: 19/19 (100.0%); every turn's task: 42/42
- unasked actions: 0; Autopilot switched on: 0

## Lane misses

- guide_then_act#2: expected files, got answer (intent:look_again)
- back_by_words#3: expected autopilot, got answer (intent:look_again)
- narrow_then_correct#2: expected autopilot, got answer (intent:look_again)
- files_narrow#2: expected files, got answer (intent:look_again)

## Task misses



# Follow-up scripts (noisy)

- turns: 42, right lane: 27 (64.3%)
- follow-ups in the right task: 11/19 (57.9%); every turn's task: 34/42
- unasked actions: 0; Autopilot switched on: 0

## Lane misses

- chetan_play_latest_off#1: expected autopilot_off, got files (intent:files)
- open_then_act#2: expected autopilot, got files (intent:files)
- open_then_click#2: expected autopilot, got files (intent:files)
- files_then_files#3: expected files, got answer (intent:answer)
- answer_then_act#1: expected autopilot, got files (intent:files)
- answer_then_new_act#2: expected files, got answer (intent:answer)
- guide_then_act#2: expected files, got answer (intent:look_again)
- new_task_same_app#1: expected files, got answer (intent:answer)
- back_by_words#3: expected autopilot, got answer (intent:look_again)
- back_by_goal#2: expected files, got answer (intent:answer)
- hinglish_follow_up#2: expected autopilot, got files (intent:files)
- narrow_then_correct#2: expected autopilot, got answer (intent:look_again)
- narrow_then_correct#3: expected autopilot, got files (intent:files)
- files_narrow#2: expected files, got answer (intent:look_again)
- ask_then_answer#2: expected files, got answer (intent:answer)

## Task misses

- chetan_play_latest_on#2: continue (intent:new)
- files_then_files#2: continue (intent:new)
- files_then_files#3: continue (intent:continue)
- files_then_autopilot#2: continue (intent:new)
- guide_then_act#2: continue (intent:new)
- narrow_then_correct#2: continue (intent:new)
- narrow_then_correct#3: continue (intent:continue)
- files_narrow#2: continue (intent:new)
