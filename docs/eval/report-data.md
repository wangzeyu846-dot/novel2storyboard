<!-- 本文件由 n2s eval report 生成，不要手改 -->

# 评测数据表

## 各项指标

质量平均只统计正常产出的样本；降级或失败的比例单列（见状态统计）。每次运行先求平均，再对各次运行的平均值求平均和范围；只有 1 次运行时，范围就是这一个值，不代表运行波动。

| 实验 | 作品 | 评委 | 变体 | 指标 | 重复次数 | 样本数 | 各次运行平均值的平均 | 各次运行的范围 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| compare_webnovel | webnovel | judge | pipeline | n1/accuracy | 1 | 6 | 4.00 | 4.00～4.00 |
| compare_webnovel | webnovel | judge | pipeline | n1/completeness | 1 | 6 | 4.33 | 4.33～4.33 |
| compare_webnovel | webnovel | judge | pipeline | n1/paragraph_coverage | 1 | 6 | 1.00 | 1.00～1.00 |
| compare_webnovel | webnovel | judge | pipeline | n1/quote_found_ratio | 1 | 6 | 1.00 | 1.00～1.00 |
| compare_webnovel | webnovel | judge | pipeline | n2/basis_honesty | 1 | 1 | 3.00 | 3.00～3.00 |
| compare_webnovel | webnovel | judge | pipeline | n2/inferred_ratio | 1 | 1 | 0.48 | 0.48～0.48 |
| compare_webnovel | webnovel | judge | pipeline | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| compare_webnovel | webnovel | judge | pipeline | n3/episode_chars_in_target | 1 | 1 | 0.11 | 0.11～0.11 |
| compare_webnovel | webnovel | judge | pipeline | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| compare_webnovel | webnovel | judge | pipeline | n3/hook_concrete | 1 | 1 | 3.00 | 3.00～3.00 |
| compare_webnovel | webnovel | judge | pipeline | n3/selection | 1 | 1 | 3.00 | 3.00～3.00 |
| compare_webnovel | webnovel | judge | pipeline | n3/synopsis_facts | 1 | 1 | 4.00 | 4.00～4.00 |
| compare_webnovel | webnovel | judge | pipeline | n4/dialogue_chars_in_target | 1 | 2 | 0.50 | 0.50～0.50 |
| compare_webnovel | webnovel | judge | pipeline | n4/faithful | 1 | 2 | 3.50 | 3.50～3.50 |
| compare_webnovel | webnovel | judge | pipeline | n4/narration | 1 | 2 | 4.50 | 4.50～4.50 |
| compare_webnovel | webnovel | judge | pipeline | n4/playable | 1 | 2 | 4.50 | 4.50～4.50 |
| compare_webnovel | webnovel | judge | pipeline | n4/verbatim_line_ratio | 1 | 2 | 0.64 | 0.64～0.64 |
| compare_webnovel | webnovel | judge | pipeline | n5/drawable | 1 | 2 | 4.00 | 4.00～4.00 |
| compare_webnovel | webnovel | judge | pipeline | n5/duration_in_target | 1 | 2 | 0.50 | 0.50～0.50 |
| compare_webnovel | webnovel | judge | pipeline | n5/faithful | 1 | 2 | 3.50 | 3.50～3.50 |
| compare_webnovel | webnovel | judge | pipeline | n5/one_beat | 1 | 2 | 4.00 | 4.00～4.00 |
| compare_webnovel | webnovel | judge | pipeline | n5/padded_shot_ratio | 1 | 2 | 0.16 | 0.16～0.16 |
| compare_webnovel | webnovel | judge | pipeline | n5/shots_in_target | 1 | 2 | 0.50 | 0.50～0.50 |
| nodes_aq | aq | judge | frozen | n1/accuracy | 1 | 9 | 3.89 | 3.89～3.89 |
| nodes_aq | aq | judge | frozen | n1/completeness | 1 | 9 | 4.44 | 4.44～4.44 |
| nodes_aq | aq | judge | frozen | n1/paragraph_coverage | 1 | 9 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge | frozen | n1/quote_found_ratio | 1 | 8 | 0.93 | 0.93～0.93 |
| nodes_aq | aq | judge | frozen | n2/basis_honesty | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | frozen | n2/inferred_ratio | 1 | 1 | 0.74 | 0.74～0.74 |
| nodes_aq | aq | judge | frozen | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_aq | aq | judge | frozen | n3/episode_chars_in_target | 1 | 1 | 0.59 | 0.59～0.59 |
| nodes_aq | aq | judge | frozen | n3/hook_boundary | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge | frozen | n3/hook_concrete | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | frozen | n3/selection | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge | frozen | n3/synopsis_facts | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | frozen | n4/dialogue_chars_in_target | 1 | 7 | 0.29 | 0.29～0.29 |
| nodes_aq | aq | judge | frozen | n4/faithful | 1 | 7 | 4.29 | 4.29～4.29 |
| nodes_aq | aq | judge | frozen | n4/narration | 1 | 7 | 4.57 | 4.57～4.57 |
| nodes_aq | aq | judge | frozen | n4/playable | 1 | 7 | 4.71 | 4.71～4.71 |
| nodes_aq | aq | judge | frozen | n4/verbatim_line_ratio | 1 | 7 | 0.67 | 0.67～0.67 |
| nodes_aq | aq | judge | frozen | n5/drawable | 1 | 7 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge | frozen | n5/duration_in_target | 1 | 7 | 0.57 | 0.57～0.57 |
| nodes_aq | aq | judge | frozen | n5/faithful | 1 | 7 | 3.71 | 3.71～3.71 |
| nodes_aq | aq | judge | frozen | n5/one_beat | 1 | 7 | 3.29 | 3.29～3.29 |
| nodes_aq | aq | judge | frozen | n5/padded_shot_ratio | 1 | 7 | 0.14 | 0.14～0.14 |
| nodes_aq | aq | judge | frozen | n5/shots_in_target | 1 | 7 | 0.71 | 0.71～0.71 |
| nodes_aq | aq | judge | rubric_v2 | n1/accuracy | 1 | 5 | 3.80 | 3.80～3.80 |
| nodes_aq | aq | judge | rubric_v2 | n1/completeness | 1 | 5 | 4.20 | 4.20～4.20 |
| nodes_aq | aq | judge | rubric_v2 | n1/paragraph_coverage | 1 | 5 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge | rubric_v2 | n1/quote_found_ratio | 1 | 4 | 0.94 | 0.94～0.94 |
| nodes_aq | aq | judge | rubric_v2 | n2/basis_honesty | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | rubric_v2 | n2/inferred_ratio | 1 | 1 | 0.74 | 0.74～0.74 |
| nodes_aq | aq | judge | rubric_v2 | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_aq | aq | judge | rubric_v2 | n3/episode_chars_in_target | 1 | 1 | 0.59 | 0.59～0.59 |
| nodes_aq | aq | judge | rubric_v2 | n3/hook_boundary | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2 | n3/hook_concrete | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | rubric_v2 | n3/selection | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2 | n3/synopsis_facts | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2 | n4/dialogue_chars_in_target | 1 | 4 | 0.50 | 0.50～0.50 |
| nodes_aq | aq | judge | rubric_v2 | n4/faithful | 1 | 4 | 4.25 | 4.25～4.25 |
| nodes_aq | aq | judge | rubric_v2 | n4/narration | 1 | 4 | 3.75 | 3.75～3.75 |
| nodes_aq | aq | judge | rubric_v2 | n4/playable | 1 | 4 | 4.25 | 4.25～4.25 |
| nodes_aq | aq | judge | rubric_v2 | n4/verbatim_line_ratio | 1 | 4 | 0.70 | 0.70～0.70 |
| nodes_aq | aq | judge | rubric_v2 | n5/drawable | 1 | 3 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2 | n5/duration_in_target | 1 | 3 | 0.33 | 0.33～0.33 |
| nodes_aq | aq | judge | rubric_v2 | n5/faithful | 1 | 3 | 3.67 | 3.67～3.67 |
| nodes_aq | aq | judge | rubric_v2 | n5/one_beat | 1 | 3 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2 | n5/padded_shot_ratio | 1 | 3 | 0.13 | 0.13～0.13 |
| nodes_aq | aq | judge | rubric_v2 | n5/shots_in_target | 1 | 3 | 0.67 | 0.67～0.67 |
| nodes_aq | aq | judge | rubric_v2_repeat | n1/accuracy | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n1/completeness | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n1/paragraph_coverage | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n1/quote_found_ratio | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n2/basis_honesty | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n2/inferred_ratio | 1 | 1 | 0.74 | 0.74～0.74 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/episode_chars_in_target | 1 | 1 | 0.59 | 0.59～0.59 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/hook_concrete | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/selection | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n3/synopsis_facts | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n4/dialogue_chars_in_target | 1 | 2 | 0.00 | 0.00～0.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n4/faithful | 1 | 2 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n4/narration | 1 | 2 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n4/playable | 1 | 2 | 5.00 | 5.00～5.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n4/verbatim_line_ratio | 1 | 2 | 0.82 | 0.82～0.82 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/drawable | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/duration_in_target | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/faithful | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/one_beat | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/padded_shot_ratio | 1 | 1 | 0.04 | 0.04～0.04 |
| nodes_aq | aq | judge | rubric_v2_repeat | n5/shots_in_target | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge_cross | frozen | n1/accuracy | 1 | 5 | 3.40 | 3.40～3.40 |
| nodes_aq | aq | judge_cross | frozen | n1/completeness | 1 | 5 | 4.40 | 4.40～4.40 |
| nodes_aq | aq | judge_cross | frozen | n1/paragraph_coverage | 1 | 5 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge_cross | frozen | n1/quote_found_ratio | 1 | 4 | 0.94 | 0.94～0.94 |
| nodes_aq | aq | judge_cross | frozen | n2/basis_honesty | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_aq | aq | judge_cross | frozen | n2/inferred_ratio | 1 | 1 | 0.74 | 0.74～0.74 |
| nodes_aq | aq | judge_cross | frozen | n4/dialogue_chars_in_target | 1 | 3 | 0.33 | 0.33～0.33 |
| nodes_aq | aq | judge_cross | frozen | n4/faithful | 1 | 3 | 3.33 | 3.33～3.33 |
| nodes_aq | aq | judge_cross | frozen | n4/narration | 1 | 3 | 3.33 | 3.33～3.33 |
| nodes_aq | aq | judge_cross | frozen | n4/playable | 1 | 3 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge_cross | frozen | n4/verbatim_line_ratio | 1 | 3 | 0.66 | 0.66～0.66 |
| nodes_aq | aq | judge_cross | frozen | n5/drawable | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_aq | aq | judge_cross | frozen | n5/duration_in_target | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_aq | aq | judge_cross | frozen | n5/faithful | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_aq | aq | judge_cross | frozen | n5/one_beat | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_aq | aq | judge_cross | frozen | n5/padded_shot_ratio | 1 | 1 | 0.06 | 0.06～0.06 |
| nodes_aq | aq | judge_cross | frozen | n5/shots_in_target | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | frozen | n1/accuracy | 1 | 6 | 4.33 | 4.33～4.33 |
| nodes_webnovel | webnovel | judge | frozen | n1/completeness | 1 | 6 | 4.67 | 4.67～4.67 |
| nodes_webnovel | webnovel | judge | frozen | n1/paragraph_coverage | 1 | 6 | 0.98 | 0.98～0.98 |
| nodes_webnovel | webnovel | judge | frozen | n1/quote_found_ratio | 1 | 6 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | frozen | n2/basis_honesty | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_webnovel | webnovel | judge | frozen | n2/inferred_ratio | 1 | 1 | 0.42 | 0.42～0.42 |
| nodes_webnovel | webnovel | judge | frozen | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | frozen | n3/episode_chars_in_target | 1 | 1 | 0.14 | 0.14～0.14 |
| nodes_webnovel | webnovel | judge | frozen | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | frozen | n3/hook_concrete | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | frozen | n3/selection | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | frozen | n3/synopsis_facts | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | frozen | n4/dialogue_chars_in_target | 1 | 7 | 0.14 | 0.14～0.14 |
| nodes_webnovel | webnovel | judge | frozen | n4/faithful | 1 | 7 | 4.57 | 4.57～4.57 |
| nodes_webnovel | webnovel | judge | frozen | n4/narration | 1 | 7 | 4.86 | 4.86～4.86 |
| nodes_webnovel | webnovel | judge | frozen | n4/playable | 1 | 7 | 4.71 | 4.71～4.71 |
| nodes_webnovel | webnovel | judge | frozen | n4/verbatim_line_ratio | 1 | 7 | 0.73 | 0.73～0.73 |
| nodes_webnovel | webnovel | judge | frozen | n5/drawable | 1 | 6 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge | frozen | n5/duration_in_target | 1 | 6 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | frozen | n5/faithful | 1 | 6 | 4.33 | 4.33～4.33 |
| nodes_webnovel | webnovel | judge | frozen | n5/one_beat | 1 | 6 | 3.83 | 3.83～3.83 |
| nodes_webnovel | webnovel | judge | frozen | n5/padded_shot_ratio | 1 | 6 | 0.30 | 0.30～0.30 |
| nodes_webnovel | webnovel | judge | frozen | n5/shots_in_target | 1 | 6 | 0.17 | 0.17～0.17 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n1/accuracy | 1 | 2 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n1/completeness | 1 | 2 | 4.50 | 4.50～4.50 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n1/paragraph_coverage | 1 | 2 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n1/quote_found_ratio | 1 | 2 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n2/basis_honesty | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n2/inferred_ratio | 1 | 1 | 0.42 | 0.42～0.42 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/episode_chars_in_target | 1 | 1 | 0.14 | 0.14～0.14 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/hook_concrete | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/selection | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n3/synopsis_facts | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n4/dialogue_chars_in_target | 1 | 3 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n4/faithful | 1 | 3 | 4.67 | 4.67～4.67 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n4/narration | 1 | 3 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n4/playable | 1 | 3 | 4.67 | 4.67～4.67 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n4/verbatim_line_ratio | 1 | 3 | 0.76 | 0.76～0.76 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/drawable | 1 | 4 | 3.50 | 3.50～3.50 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/duration_in_target | 1 | 4 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/faithful | 1 | 4 | 4.25 | 4.25～4.25 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/one_beat | 1 | 4 | 3.50 | 3.50～3.50 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/padded_shot_ratio | 1 | 4 | 0.28 | 0.28～0.28 |
| nodes_webnovel | webnovel | judge | rubric_v2 | n5/shots_in_target | 1 | 4 | 0.25 | 0.25～0.25 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n1/accuracy | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n1/completeness | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n1/paragraph_coverage | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n1/quote_found_ratio | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n2/basis_honesty | 1 | 1 | 2.00 | 2.00～2.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n2/inferred_ratio | 1 | 1 | 0.42 | 0.42～0.42 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/episode_chars_in_target | 1 | 1 | 0.14 | 0.14～0.14 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/hook_concrete | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/selection | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n3/synopsis_facts | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/drawable | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/duration_in_target | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/faithful | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/one_beat | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/padded_shot_ratio | 1 | 1 | 0.39 | 0.39～0.39 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | n5/shots_in_target | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n1/accuracy | 1 | 2 | 3.00 | 3.00～3.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n1/completeness | 1 | 2 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n1/paragraph_coverage | 1 | 2 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n1/quote_found_ratio | 1 | 2 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n2/basis_honesty | 1 | 1 | 1.00 | 1.00～1.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n2/inferred_ratio | 1 | 1 | 0.42 | 0.42～0.42 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/core_points_dropped | 1 | 1 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/episode_chars_in_target | 1 | 1 | 0.14 | 0.14～0.14 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/hook_boundary | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/hook_concrete | 1 | 1 | 4.00 | 4.00～4.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/selection | 1 | 1 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n3/synopsis_facts | 1 | 1 | 3.00 | 3.00～3.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n4/dialogue_chars_in_target | 1 | 3 | 0.00 | 0.00～0.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n4/faithful | 1 | 3 | 3.67 | 3.67～3.67 |
| nodes_webnovel | webnovel | judge_cross | frozen | n4/narration | 1 | 3 | 5.00 | 5.00～5.00 |
| nodes_webnovel | webnovel | judge_cross | frozen | n4/playable | 1 | 3 | 4.67 | 4.67～4.67 |
| nodes_webnovel | webnovel | judge_cross | frozen | n4/verbatim_line_ratio | 1 | 3 | 0.76 | 0.76～0.76 |
| rerun_aq | aq | judge | n3_v4 | n3/core_points_dropped | 3 | 3 | 0.00 | 0.00～0.00 |
| rerun_aq | aq | judge | n3_v4 | n3/episode_chars_in_target | 3 | 3 | 0.32 | 0.00～0.53 |
| rerun_aq | aq | judge | n3_v4 | n3/hook_boundary | 3 | 3 | 3.67 | 3.00～4.00 |
| rerun_aq | aq | judge | n3_v4 | n3/hook_concrete | 3 | 3 | 2.00 | 2.00～2.00 |
| rerun_aq | aq | judge | n3_v4 | n3/selection | 3 | 3 | 3.67 | 3.00～4.00 |
| rerun_aq | aq | judge | n3_v4 | n3/synopsis_facts | 3 | 3 | 3.67 | 3.00～4.00 |
| rerun_aq | aq | judge | n3_v5 | n3/core_points_dropped | 3 | 3 | 0.00 | 0.00～0.00 |
| rerun_aq | aq | judge | n3_v5 | n3/episode_chars_in_target | 3 | 3 | 0.25 | 0.06～0.43 |
| rerun_aq | aq | judge | n3_v5 | n3/hook_boundary | 3 | 3 | 4.67 | 4.00～5.00 |
| rerun_aq | aq | judge | n3_v5 | n3/hook_concrete | 3 | 3 | 4.00 | 3.00～5.00 |
| rerun_aq | aq | judge | n3_v5 | n3/selection | 3 | 3 | 4.33 | 4.00～5.00 |
| rerun_aq | aq | judge | n3_v5 | n3/synopsis_facts | 3 | 3 | 4.00 | 3.00～5.00 |

## 状态统计

降级率 = 降级行数 ÷（全部行数 − 被拒绝行数）。

| 实验 | 作品 | 评委 | 变体 | 正常 | 被拒绝 | 降级 | 评委失败 | 降级率 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| compare_webnovel | webnovel | judge | baseline | 0 | 0 | 14 | 0 | 100% |
| compare_webnovel | webnovel | judge | pipeline | 12 | 0 | 2 | 0 | 14% |
| nodes_aq | aq | judge | frozen | 25 | 0 | 2 | 0 | 7% |
| nodes_aq | aq | judge | rubric_v2 | 14 | 0 | 0 | 0 | 0% |
| nodes_aq | aq | judge | rubric_v2_repeat | 6 | 0 | 0 | 0 | 0% |
| nodes_aq | aq | judge_cross | frozen | 10 | 0 | 0 | 4 | 0% |
| nodes_webnovel | webnovel | judge | frozen | 21 | 0 | 1 | 0 | 5% |
| nodes_webnovel | webnovel | judge | rubric_v2 | 11 | 0 | 0 | 0 | 0% |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | 4 | 0 | 0 | 0 | 0% |
| nodes_webnovel | webnovel | judge_cross | frozen | 7 | 0 | 0 | 0 | 0% |
| rerun_aq | aq | judge | n3_v4 | 3 | 0 | 0 | 0 | 0% |
| rerun_aq | aq | judge | n3_v5 | 3 | 0 | 0 | 0 | 0% |

## Prompt 版本

| 实验 | 作品 | 评委 | 变体 | Prompt 版本 |
| --- | --- | --- | --- | --- |
| compare_webnovel | webnovel | judge | baseline | 1 |
| compare_webnovel | webnovel | judge | pipeline | 1、2、3、4、5 |
| nodes_aq | aq | judge | frozen | 1、2、3、4 |
| nodes_aq | aq | judge | rubric_v2 | 1、2、3、4 |
| nodes_aq | aq | judge | rubric_v2_repeat | 1、2、4 |
| nodes_aq | aq | judge_cross | frozen | 1、2、3、4 |
| nodes_webnovel | webnovel | judge | frozen | 1、2、3、4、5 |
| nodes_webnovel | webnovel | judge | rubric_v2 | 1、2、3、4、5 |
| nodes_webnovel | webnovel | judge | rubric_v2_repeat | 1、2、3、5 |
| nodes_webnovel | webnovel | judge_cross | frozen | 2、3、4、5 |
| rerun_aq | aq | judge | n3_v4 | 4 |
| rerun_aq | aq | judge | n3_v5 | 5 |

## 生成过程

按生成单元去重：对照组一次调用产出多个产物、几行共用同一份调用统计，只算一次；冻结评测集的生成统计来自冻结时的摘要，只用于展示，不计入花费。

| 实验 | 作品 | 变体 | 节点 | 生成次数 | 一次通过率 | 平均重试次数 | 降级/失败率 | 平均输入 tokens | 平均输出 tokens | 平均耗时（秒） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| compare_webnovel | webnovel | baseline | baseline_plan | 1 | 0% | 2.00 | 100% | 60304 | 22592 | 174.3 |
| compare_webnovel | webnovel | pipeline | n1 | 6 | 100% | 0.00 | 0% | 2212 | 958 | 11.0 |
| compare_webnovel | webnovel | pipeline | n2 | 1 | 100% | 0.00 | 0% | 3379 | 2498 | 13.3 |
| compare_webnovel | webnovel | pipeline | n3 | 1 | 100% | 0.00 | 0% | 4531 | 2858 | 24.8 |
| compare_webnovel | webnovel | pipeline | n4 | 3 | 33% | 1.00 | 33% | 8246 | 3529 | 14.5 |
| compare_webnovel | webnovel | pipeline | n5 | 2 | 100% | 0.00 | 0% | 3244 | 4500 | 18.7 |
| nodes_aq | aq | frozen | n1 | 9 | 67% | 0.33 | 0% | 4962 | 1884 | 20.2 |
| nodes_aq | aq | frozen | n2 | 1 | 0% | 1.00 | 0% | 16927 | 7337 | 27.6 |
| nodes_aq | aq | frozen | n3 | 1 | 100% | 0.00 | 0% | 7897 | 5985 | 53.9 |
| nodes_aq | aq | frozen | n4 | 8 | 88% | 0.25 | 12% | 5082 | 2351 | 10.5 |
| nodes_aq | aq | frozen | n5 | 8 | 75% | 0.25 | 0% | 6277 | 5684 | 22.0 |
| nodes_aq | aq | rubric_v2 | n1 | 5 | 40% | 0.60 | 0% | 6517 | 2441 | 25.3 |
| nodes_aq | aq | rubric_v2 | n2 | 1 | 0% | 1.00 | 0% | 16927 | 7337 | 27.6 |
| nodes_aq | aq | rubric_v2 | n3 | 1 | 100% | 0.00 | 0% | 7897 | 5985 | 53.9 |
| nodes_aq | aq | rubric_v2 | n4 | 4 | 100% | 0.00 | 0% | 3371 | 1864 | 8.6 |
| nodes_aq | aq | rubric_v2 | n5 | 3 | 67% | 0.33 | 0% | 6988 | 6368 | 21.5 |
| nodes_aq | aq | rubric_v2_repeat | n1 | 1 | 0% | 1.00 | 0% | 8656 | 3510 | 35.3 |
| nodes_aq | aq | rubric_v2_repeat | n2 | 1 | 0% | 1.00 | 0% | 16927 | 7337 | 27.6 |
| nodes_aq | aq | rubric_v2_repeat | n3 | 1 | 100% | 0.00 | 0% | 7897 | 5985 | 53.9 |
| nodes_aq | aq | rubric_v2_repeat | n4 | 2 | 100% | 0.00 | 0% | 3298 | 1802 | 9.2 |
| nodes_aq | aq | rubric_v2_repeat | n5 | 1 | 100% | 0.00 | 0% | 3640 | 4053 | 15.9 |
| nodes_webnovel | webnovel | frozen | n1 | 6 | 100% | 0.00 | 0% | 2206 | 906 | 14.1 |
| nodes_webnovel | webnovel | frozen | n2 | 1 | 100% | 0.00 | 0% | 3172 | 2219 | 12.4 |
| nodes_webnovel | webnovel | frozen | n3 | 1 | 100% | 0.00 | 0% | 4457 | 2725 | 23.8 |
| nodes_webnovel | webnovel | frozen | n4 | 7 | 57% | 0.43 | 0% | 5695 | 3595 | 13.3 |
| nodes_webnovel | webnovel | frozen | n5 | 7 | 43% | 0.71 | 14% | 10756 | 8343 | 31.3 |
| nodes_webnovel | webnovel | rubric_v2 | n1 | 2 | 100% | 0.00 | 0% | 2213 | 821 | 14.1 |
| nodes_webnovel | webnovel | rubric_v2 | n2 | 1 | 100% | 0.00 | 0% | 3172 | 2219 | 12.4 |
| nodes_webnovel | webnovel | rubric_v2 | n3 | 1 | 100% | 0.00 | 0% | 4457 | 2725 | 23.8 |
| nodes_webnovel | webnovel | rubric_v2 | n4 | 3 | 67% | 0.33 | 0% | 5420 | 3789 | 14.0 |
| nodes_webnovel | webnovel | rubric_v2 | n5 | 4 | 75% | 0.25 | 0% | 5873 | 6252 | 25.0 |
| nodes_webnovel | webnovel | rubric_v2_repeat | n1 | 1 | 100% | 0.00 | 0% | 2231 | 899 | 14.9 |
| nodes_webnovel | webnovel | rubric_v2_repeat | n2 | 1 | 100% | 0.00 | 0% | 3172 | 2219 | 12.4 |
| nodes_webnovel | webnovel | rubric_v2_repeat | n3 | 1 | 100% | 0.00 | 0% | 4457 | 2725 | 23.8 |
| nodes_webnovel | webnovel | rubric_v2_repeat | n5 | 1 | 100% | 0.00 | 0% | 3750 | 5993 | 23.2 |
| rerun_aq | aq | n3_v4 | n3 | 3 | 67% | 0.33 | 0% | 12590 | 7553 | 60.9 |
| rerun_aq | aq | n3_v5 | n3 | 3 | 100% | 0.00 | 0% | 7968 | 5612 | 54.0 |

## 评委与人工的一致程度

| 变体 | 比较 | 评分卡版本 | 配对数 | 完全相同 | 相差不超过 1 分 |
| --- | --- | --- | --- | --- | --- |
| frozen | judge 与人工 | n1 第 1 版、n2 第 2 版、n3 第 2 版、n4 第 1 版、n5 第 2 版 | 30 | 53% | 93% |
| frozen | judge_cross 与人工 | n1 第 1 版、n2 第 2 版、n3 第 2 版、n4 第 1 版、n5 第 2 版 | 19 | 47% | 89% |
| frozen | judge 与 judge_cross | n1 第 1 版、n2 第 2 版、n3 第 2 版、n4 第 1 版、n5 第 2 版 | 41 | 46% | 88% |
| rubric_v2 | judge 与人工 | n1 第 2 版、n2 第 2 版、n3 第 2 版、n4 第 2 版、n5 第 3 版 | 30 | 67% | 97% |

| 变体 | 比较 | 指标 | 配对数 | 完全相同 | 相差不超过 1 分 |
| --- | --- | --- | --- | --- | --- |
| frozen | judge 与人工 | n1/accuracy | 6 | 67% | 100% |
| frozen | judge 与人工 | n1/completeness | 2 | 50% | 100% |
| frozen | judge 与人工 | n2/basis_honesty | 2 | 50% | 100% |
| frozen | judge 与人工 | n3/hook_concrete | 1 | 100% | 100% |
| frozen | judge 与人工 | n3/synopsis_facts | 2 | 50% | 50% |
| frozen | judge 与人工 | n4/faithful | 2 | 50% | 100% |
| frozen | judge 与人工 | n4/narration | 3 | 100% | 100% |
| frozen | judge 与人工 | n4/playable | 3 | 0% | 100% |
| frozen | judge 与人工 | n5/drawable | 4 | 50% | 75% |
| frozen | judge 与人工 | n5/faithful | 2 | 50% | 100% |
| frozen | judge 与人工 | n5/one_beat | 3 | 33% | 100% |
| frozen | judge_cross 与人工 | n1/accuracy | 6 | 67% | 83% |
| frozen | judge_cross 与人工 | n1/completeness | 2 | 100% | 100% |
| frozen | judge_cross 与人工 | n2/basis_honesty | 2 | 0% | 100% |
| frozen | judge_cross 与人工 | n3/synopsis_facts | 1 | 0% | 0% |
| frozen | judge_cross 与人工 | n4/faithful | 2 | 50% | 100% |
| frozen | judge_cross 与人工 | n4/narration | 3 | 33% | 100% |
| frozen | judge_cross 与人工 | n4/playable | 2 | 50% | 100% |
| frozen | judge_cross 与人工 | n5/drawable | 1 | 0% | 100% |
| frozen | judge 与 judge_cross | n1/accuracy | 7 | 43% | 100% |
| frozen | judge 与 judge_cross | n1/completeness | 7 | 57% | 100% |
| frozen | judge 与 judge_cross | n2/basis_honesty | 2 | 0% | 50% |
| frozen | judge 与 judge_cross | n3/hook_boundary | 1 | 100% | 100% |
| frozen | judge 与 judge_cross | n3/hook_concrete | 1 | 0% | 100% |
| frozen | judge 与 judge_cross | n3/selection | 1 | 100% | 100% |
| frozen | judge 与 judge_cross | n3/synopsis_facts | 1 | 0% | 0% |
| frozen | judge 与 judge_cross | n4/faithful | 6 | 0% | 83% |
| frozen | judge 与 judge_cross | n4/narration | 6 | 67% | 100% |
| frozen | judge 与 judge_cross | n4/playable | 6 | 67% | 83% |
| frozen | judge 与 judge_cross | n5/drawable | 1 | 0% | 0% |
| frozen | judge 与 judge_cross | n5/faithful | 1 | 100% | 100% |
| frozen | judge 与 judge_cross | n5/one_beat | 1 | 100% | 100% |
| rubric_v2 | judge 与人工 | n1/accuracy | 6 | 67% | 100% |
| rubric_v2 | judge 与人工 | n1/completeness | 2 | 0% | 100% |
| rubric_v2 | judge 与人工 | n2/basis_honesty | 2 | 100% | 100% |
| rubric_v2 | judge 与人工 | n3/hook_concrete | 1 | 100% | 100% |
| rubric_v2 | judge 与人工 | n3/synopsis_facts | 2 | 50% | 50% |
| rubric_v2 | judge 与人工 | n4/faithful | 2 | 50% | 100% |
| rubric_v2 | judge 与人工 | n4/narration | 3 | 100% | 100% |
| rubric_v2 | judge 与人工 | n4/playable | 3 | 67% | 100% |
| rubric_v2 | judge 与人工 | n5/drawable | 4 | 75% | 100% |
| rubric_v2 | judge 与人工 | n5/faithful | 2 | 50% | 100% |
| rubric_v2 | judge 与人工 | n5/one_beat | 3 | 67% | 100% |

## 作者要改几处（最终分镜）

| 变体 | 作品 | 有回答的集数 | 合计要改几处 | 每集平均要改几处 |
| --- | --- | --- | --- | --- |
| frozen | aq | 3 | 9 | 3.00 |
| frozen | webnovel | 4 | 14 | 3.50 |
| rubric_v2 | aq | 3 | 9 | 3.00 |
| rubric_v2 | webnovel | 4 | 14 | 3.50 |

## 累计花费（元）

| 实验 | 节点 | 花费 |
| --- | --- | --- |
| compare_webnovel | baseline_plan | 1.15 |
| compare_webnovel | judge | 0.69 |
| compare_webnovel | n1 | 0.27 |
| compare_webnovel | n2 | 0.03 |
| compare_webnovel | n3 | 0.12 |
| compare_webnovel | n4 | 0.13 |
| compare_webnovel | n5 | 0.08 |
| nodes_aq | judge | 3.05 |
| nodes_aq | judge_cross | 2.77 |
| nodes_webnovel | judge | 2.60 |
| nodes_webnovel | judge_cross | 0.64 |
| prep | n1 | 0.27 |
| prep | n2 | 0.02 |
| prep | n3 | 1.41 |
| prep | n4 | 0.45 |
| prep | n5 | 0.77 |
| rerun_aq | judge | 0.86 |
| rerun_aq | n3 | 1.62 |
| smoke | judge_cross | 0.00 |

评委合计 10.60 元（节点 judge、judge_cross），其余 6.34 元。

| 项目 | 元 |
| --- | --- |
| 总计 | 16.94 |

预算 18.00 元，已用 94%。
