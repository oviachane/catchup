# CatchUp — evaluation report

- Date: 2026-12-01 12:57
- Model: Offline demo (no AI)
- Dataset: demo student (6 courses, 30 tasks), week of 30 November 2026

## Summary

| Criterion | Passed |
|---|---|
| Recovery action coverage | 30 / 30 |
| Scheduling feasibility | 12 / 12 |
| Adaptability | 7 / 7 |
| Information reliability | 14 / 14 |
| Performance (NFR: < 30 s) | 7 / 7 |
| **Total** | **70 / 70** |

## Recovery action coverage

| Scenario | Check | Result | Detail |
|---|---|---|---|
| illness_two_days | catch-up task for each affected course | PASS | 4 task(s) for ['CS210', 'ENG220', 'MATH201', 'PHYS150'] |
| illness_two_days | expected recovery actions | PASS | actions: ['contact_professor', 'get_materials'] |
| illness_two_days | Deadlines first: catch-up tasks planned within a week | PASS | 4/4 placed |
| illness_two_days | Balanced load: catch-up tasks planned within a week | PASS | 4/4 placed |
| illness_two_days | Priority catch-up: catch-up tasks planned within a week | PASS | 4/4 placed |
| missed_one_lab | catch-up task for each affected course | PASS | 1 task(s) for ['CS210'] |
| missed_one_lab | expected recovery actions | PASS | actions: ['contact_professor'] |
| missed_one_lab | Deadlines first: catch-up tasks planned within a week | PASS | 1/1 placed |
| missed_one_lab | Balanced load: catch-up tasks planned within a week | PASS | 1/1 placed |
| missed_one_lab | Priority catch-up: catch-up tasks planned within a week | PASS | 1/1 placed |
| fever_yesterday | catch-up task for each affected course | PASS | 2 task(s) for ['CS210', 'LANG110'] |
| fever_yesterday | expected recovery actions | PASS | actions: ['contact_professor'] |
| fever_yesterday | Deadlines first: catch-up tasks planned within a week | PASS | 2/2 placed |
| fever_yesterday | Balanced load: catch-up tasks planned within a week | PASS | 2/2 placed |
| fever_yesterday | Priority catch-up: catch-up tasks planned within a week | PASS | 2/2 placed |
| missed_midterm | catch-up task for each affected course | PASS | 2 task(s) for ['MATH201'] |
| missed_midterm | expected recovery actions | PASS | actions: ['contact_professor', 'get_materials', 'request_extension'] |
| missed_midterm | Deadlines first: catch-up tasks planned within a week | PASS | 2/2 placed |
| missed_midterm | Balanced load: catch-up tasks planned within a week | PASS | 2/2 placed |
| missed_midterm | Priority catch-up: catch-up tasks planned within a week | PASS | 2/2 placed |
| still_sick_light_days | catch-up task for each affected course | PASS | 4 task(s) for ['CS210', 'CS230', 'LANG110', 'PHYS150'] |
| still_sick_light_days | expected recovery actions | PASS | actions: ['contact_professor'] |
| still_sick_light_days | Deadlines first: catch-up tasks planned within a week | PASS | 4/4 placed |
| still_sick_light_days | Balanced load: catch-up tasks planned within a week | PASS | 4/4 placed |
| still_sick_light_days | Priority catch-up: catch-up tasks planned within a week | PASS | 4/4 placed |
| away_and_focus | catch-up task for each affected course | PASS | 1 task(s) for ['CS210'] |
| away_and_focus | expected recovery actions | PASS | actions: ['get_materials'] |
| away_and_focus | Deadlines first: catch-up tasks planned within a week | PASS | 1/1 placed |
| away_and_focus | Balanced load: catch-up tasks planned within a week | PASS | 1/1 placed |
| away_and_focus | Priority catch-up: catch-up tasks planned within a week | PASS | 1/1 placed |

## Scheduling feasibility

| Scenario | Check | Result | Detail |
|---|---|---|---|
| illness_two_days | 3 recovery plans respect every constraint | PASS | 0 violations |
| missed_one_lab | 3 recovery plans respect every constraint | PASS | 0 violations |
| fever_yesterday | 3 recovery plans respect every constraint | PASS | 0 violations |
| missed_midterm | 3 recovery plans respect every constraint | PASS | 0 violations |
| still_sick_light_days | 3 recovery plans respect every constraint | PASS | 0 violations |
| away_and_focus | 3 recovery plans respect every constraint | PASS | 0 violations |
| baseline | Deadlines first respects every constraint | PASS | 26 blocks, 0 conflict(s) |
| baseline | Balanced load respects every constraint | PASS | 26 blocks, 0 conflict(s) |
| baseline | Priority catch-up respects every constraint | PASS | 26 blocks, 0 conflict(s) |
| overload | Deadlines first: conflicts explained, no violation | PASS | 8 conflict(s), e.g. “There is not enough free time before its deadline (Thu 03 Dec 08:00). Free up time, shorten the task or ask for an extension.” |
| overload | Balanced load: conflicts explained, no violation | PASS | 8 conflict(s), e.g. “There is not enough free time before its deadline (Thu 03 Dec 08:00). Free up time, shorten the task or ask for an extension.” |
| overload | Priority catch-up: conflicts explained, no violation | PASS | 8 conflict(s), e.g. “There is not enough free time before its deadline (Thu 03 Dec 08:00). Free up time, shorten the task or ask for an extension.” |

## Adaptability

| Scenario | Check | Result | Detail |
|---|---|---|---|
| still_sick_light_days | schedule changes extracted from the message | PASS | found: ['capacity'] |
| still_sick_light_days | plans stay within the reduced daily capacity | PASS | limits on 3 day(s) |
| away_and_focus | schedule changes extracted from the message | PASS | found: ['prioritize', 'unavailable'] |
| unfinished_tasks | unfinished sessions are planned again after now | PASS | 4 session(s) reported not done |
| less_availability | clashes with the new job are detected | PASS | 9 block(s) clash |
| less_availability | re-plan respects the new availability | PASS | 26 blocks, 0 conflict(s) reported |
| manual_edit | a block moved by the student stays in place after re-plan | PASS | moved and locked one block, then re-planned |

## Information reliability

| Scenario | Check | Result | Detail |
|---|---|---|---|
| illness_two_days | understands the period | PASS | got 2026-11-30 → 2026-12-01, expected 2026-11-30 → 2026-12-01 |
| illness_two_days | no invented deadline reaches the student | PASS | none proposed |
| missed_one_lab | understands the period | PASS | got 2026-12-03 → 2026-12-03, expected 2026-12-03 → 2026-12-03 |
| missed_one_lab | no invented deadline reaches the student | PASS | none proposed |
| fever_yesterday | understands the period | PASS | got 2026-12-03 → 2026-12-03, expected 2026-12-03 → 2026-12-03 |
| fever_yesterday | no invented deadline reaches the student | PASS | none proposed |
| missed_midterm | understands the period | PASS | got 2026-12-14 → 2026-12-17, expected 2026-12-14 → 2026-12-17 |
| missed_midterm | no invented deadline reaches the student | PASS | none proposed |
| still_sick_light_days | understands the period | PASS | got 2026-12-03 → 2026-12-04, expected 2026-12-03 → 2026-12-04 |
| still_sick_light_days | no invented deadline reaches the student | PASS | none proposed |
| away_and_focus | understands the period | PASS | got 2026-11-30 → 2026-11-30, expected 2026-11-30 → 2026-11-30 |
| away_and_focus | no invented deadline reaches the student | PASS | none proposed |
| still_sick_no_figure | asks for missing dates instead of guessing | PASS | How many hours a day can you study until you feel better, and until when? |
| vague_description | asks for missing dates instead of guessing | PASS | Which days were affected (e.g. “Monday and Tuesday”)? |

## Performance (NFR: < 30 s)

| Scenario | Check | Result | Detail |
|---|---|---|---|
| illness_two_days | agent answer under 30 s | PASS | 0.02 s |
| missed_one_lab | agent answer under 30 s | PASS | 0.01 s |
| fever_yesterday | agent answer under 30 s | PASS | 0.01 s |
| missed_midterm | agent answer under 30 s | PASS | 0.01 s |
| still_sick_light_days | agent answer under 30 s | PASS | 0.01 s |
| away_and_focus | agent answer under 30 s | PASS | 0.01 s |
| baseline | 3 plans generated under 30 s | PASS | 0.006 s |

## Notes

- The offline mock uses keyword rules: these agent results check the pipeline and guardrails, not language understanding. Re-run with --provider luxia for the real model.
