# Linxicon agent: report tables

Generated 2026-12-06T20:40:02+00:00 from `runs`: 759 scored Games (daily: 199, practice-eval: 360, practice-train: 200). Unsolved Games count at the full Placement Budget (48) in `placements_all`; a stopped Game is unsolved. Paired tests: exact McNemar for solves (Newcombe's 95% CI on the difference), exact Wilcoxon signed-rank for Placements (95% t-interval on the mean difference).

## 1. Generator ladder: Daily

| player | games | won | budget_lost | game_cap_lost | stopped | solve_rate | solve_low | solve_high | placements_solved | placements_all | placements_median | chain |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| a | 15 | 14 | 1 | 0 | 0 | 0.933 | 0.702 | 0.988 | 16.9 | 19.0 | 11 | 6.4 |
| b | 15 | 14 | 1 | 0 | 0 | 0.933 | 0.702 | 0.988 | 21.2 | 23.0 | 17 | 7.0 |
| c-off | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 9.1 | 14.3 | 8 | 5.8 |
| J-off | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 11.5 | 16.3 | 9 | 6.8 |
| human | 16 | 16 | 0 | 0 | 0 | 1.000 | 0.806 | 1.000 | 11.3 | 11.3 | 8.5 | 6.5 |

## 1. Generator ladder: Daily, paired

A − B on the Dailies both played. Negative Placements: A used fewer.

| a | b | units | solve_diff | solve_low | solve_high | only_a | only_b | mcnemar_p | placements_diff | placements_low | placements_high | fewer | more | tied | wilcoxon_p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| b | a | 15 | 0.000 | -0.242 | 0.242 | 1 | 1 | 1.000 | 4.0 | -3.6 | 11.6 | 4 | 11 | 0 | 0.182 |
| c-off | b | 15 | -0.067 | -0.324 | 0.193 | 1 | 2 | 1.000 | -8.7 | -16.8 | -0.6 | 13 | 2 | 0 | 0.024 |
| J-off | c-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 2.1 | -3.9 | 8.0 | 4 | 10 | 1 | 0.222 |
| a | human | 15 | -0.067 | -0.298 | 0.144 | 0 | 1 | 1.000 | 8.3 | 0.6 | 15.9 | 5 | 10 | 0 | 0.070 |
| b | human | 15 | -0.067 | -0.298 | 0.144 | 0 | 1 | 1.000 | 12.3 | 5.3 | 19.2 | 2 | 13 | 0 | 0.002 |
| c-off | human | 15 | -0.133 | -0.379 | 0.092 | 0 | 2 | 0.500 | 3.5 | -5.8 | 12.8 | 7 | 8 | 0 | 0.924 |
| J-off | human | 15 | -0.133 | -0.379 | 0.092 | 0 | 2 | 0.500 | 5.6 | -2.2 | 13.4 | 6 | 8 | 1 | 0.167 |

## 1b. Joined Players: Daily

N-off, N-list and P joined the Roster on Nov 24, after the freeze, so they have fewer Dailies.

| player | games | won | budget_lost | game_cap_lost | stopped | solve_rate | solve_low | solve_high | placements_solved | placements_all | placements_median | chain |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| N-off | 11 | 11 | 0 | 0 | 0 | 1.000 | 0.741 | 1.000 | 15.0 | 15.0 | 10 | 6.5 |
| N-list | 11 | 11 | 0 | 0 | 0 | 1.000 | 0.741 | 1.000 | 3.2 | 3.2 | 3 | 4.4 |
| P | 11 | 11 | 0 | 0 | 0 | 1.000 | 0.741 | 1.000 | 3.4 | 3.4 | 2 | 4.4 |
| J-off | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 11.5 | 16.3 | 9 | 6.8 |
| human | 16 | 16 | 0 | 0 | 0 | 1.000 | 0.806 | 1.000 | 11.3 | 11.3 | 8.5 | 6.5 |

## 1b. Joined Players: Daily, paired

A − B on the Dailies both played.

| a | b | units | solve_diff | solve_low | solve_high | only_a | only_b | mcnemar_p | placements_diff | placements_low | placements_high | fewer | more | tied | wilcoxon_p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| N-off | J-off | 11 | 0.091 | -0.178 | 0.377 | 1 | 0 | 1.000 | 0.0 | -8.8 | 8.8 | 6 | 4 | 1 | 0.865 |
| N-list | N-off | 11 | 0.000 | -0.259 | 0.259 | 0 | 0 | 1.000 | -11.8 | -20.4 | -3.3 | 10 | 1 | 0 | 0.002 |
| P | N-list | 11 | 0.000 | -0.259 | 0.259 | 0 | 0 | 1.000 | 0.2 | -2.0 | 2.3 | 3 | 4 | 4 | 1.000 |
| N-off | human | 11 | 0.000 | -0.259 | 0.259 | 0 | 0 | 1.000 | 6.2 | -3.7 | 16.1 | 3 | 8 | 0 | 0.240 |
| N-list | human | 11 | 0.000 | -0.259 | 0.259 | 0 | 0 | 1.000 | -5.6 | -9.7 | -1.6 | 9 | 0 | 2 | 0.004 |
| P | human | 11 | 0.000 | -0.259 | 0.259 | 0 | 0 | 1.000 | -5.5 | -10.0 | -0.9 | 10 | 1 | 0 | 0.022 |

## 1. Generator ladder: Practice-eval

| player | games | won | budget_lost | game_cap_lost | stopped | solve_rate | solve_low | solve_high | placements_solved | placements_all | placements_median | chain |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| a | 20 | 17 | 2 | 1 | 0 | 0.850 | 0.640 | 0.948 | 17.7 | 22.2 | 21.0 | 6.7 |
| b | 20 | 18 | 0 | 2 | 0 | 0.900 | 0.699 | 0.972 | 15.3 | 18.6 | 13.5 | 5.4 |
| c-off | 20 | 20 | 0 | 0 | 0 | 1.000 | 0.839 | 1.000 | 15.2 | 15.2 | 11.5 | 6.7 |
| J-off | 20 | 19 | 1 | 0 | 0 | 0.950 | 0.764 | 0.991 | 10.6 | 12.4 | 9.5 | 5.6 |

## 1. Generator ladder: Practice-eval, paired

A − B on the pairs both played.

| a | b | units | solve_diff | solve_low | solve_high | only_a | only_b | mcnemar_p | placements_diff | placements_low | placements_high | fewer | more | tied | wilcoxon_p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| b | a | 20 | 0.050 | -0.185 | 0.282 | 3 | 2 | 1.000 | -3.7 | -10.7 | 3.3 | 11 | 7 | 2 | 0.436 |
| c-off | b | 20 | 0.100 | -0.077 | 0.301 | 2 | 0 | 0.500 | -3.3 | -9.3 | 2.7 | 12 | 6 | 2 | 0.126 |
| J-off | c-off | 20 | -0.050 | -0.236 | 0.116 | 0 | 1 | 1.000 | -2.8 | -9.4 | 3.8 | 8 | 11 | 1 | 0.867 |

## 2. KB grid (Daily)

Players: generator-condition; `off` = off, `daily` = Daily-learned, `practice` = Practice-frozen, `practice-daily` = Practice + Daily.

| player | games | won | budget_lost | game_cap_lost | stopped | solve_rate | solve_low | solve_high | placements_solved | placements_all | placements_median | chain |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| c-off | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 9.1 | 14.3 | 8 | 5.8 |
| c-daily | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 12.7 | 17.4 | 12 | 6.6 |
| c-practice | 15 | 13 | 0 | 2 | 0 | 0.867 | 0.621 | 0.963 | 13.8 | 18.3 | 13 | 6.5 |
| c-practice-daily | 15 | 14 | 1 | 0 | 0 | 0.933 | 0.702 | 0.988 | 20.6 | 22.4 | 16 | 6.6 |
| J-off | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 11.5 | 16.3 | 9 | 6.8 |
| J-daily | 15 | 13 | 2 | 0 | 0 | 0.867 | 0.621 | 0.963 | 10.7 | 15.7 | 11 | 6.1 |
| J-practice | 15 | 13 | 2 | 0 | 0 | 0.867 | 0.621 | 0.963 | 13.8 | 18.4 | 15 | 6.4 |
| J-practice-daily | 15 | 13 | 1 | 1 | 0 | 0.867 | 0.621 | 0.963 | 12.2 | 16.9 | 12 | 6.0 |

## 2. KB grid (Daily), each condition vs off

| a | b | units | solve_diff | solve_low | solve_high | only_a | only_b | mcnemar_p | placements_diff | placements_low | placements_high | fewer | more | tied | wilcoxon_p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| c-daily | c-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 3.1 | -5.7 | 12.0 | 3 | 10 | 2 | 0.184 |
| c-practice | c-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 4.1 | 0.5 | 7.7 | 2 | 9 | 4 | 0.031 |
| c-practice-daily | c-off | 15 | 0.067 | -0.114 | 0.279 | 1 | 0 | 1.000 | 8.1 | -0.6 | 16.9 | 3 | 11 | 1 | 0.026 |
| J-daily | J-off | 15 | 0.000 | -0.150 | 0.150 | 0 | 0 | 1.000 | -0.7 | -4.1 | 2.7 | 6 | 7 | 2 | 0.907 |
| J-practice | J-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 2.1 | -5.5 | 9.7 | 4 | 9 | 2 | 0.297 |
| J-practice-daily | J-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 0.6 | -7.6 | 8.8 | 8 | 4 | 3 | 0.635 |

## 3. (c) vs (J), matched

(c) − (J) on the units both played, per KB condition (Daily) and per Checkpoint (Practice-eval).

| group | a | b | units | solve_diff | solve_low | solve_high | only_a | only_b | mcnemar_p | placements_diff | placements_low | placements_high | fewer | more | tied | wilcoxon_p |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| daily | c-off | J-off | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | -2.1 | -8.0 | 3.9 | 10 | 4 | 1 | 0.222 |
| daily | c-daily | J-daily | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | 1.7 | -8.7 | 12.2 | 6 | 8 | 1 | 0.572 |
| daily | c-practice | J-practice | 15 | 0.000 | -0.223 | 0.223 | 1 | 1 | 1.000 | -0.1 | -6.0 | 5.9 | 8 | 4 | 3 | 0.479 |
| daily | c-practice-daily | J-practice-daily | 15 | 0.067 | -0.114 | 0.279 | 1 | 0 | 1.000 | 5.5 | -3.1 | 14.1 | 4 | 10 | 1 | 0.093 |
| practice-eval | c-off | J-off | 20 | 0.050 | -0.116 | 0.236 | 1 | 0 | 1.000 | 2.8 | -3.8 | 9.4 | 11 | 8 | 1 | 0.867 |
| practice-eval | c-cp5 | J-cp5 | 20 | -0.050 | -0.236 | 0.116 | 0 | 1 | 1.000 | 4.0 | -2.2 | 10.2 | 6 | 13 | 1 | 0.245 |
| practice-eval | c-cp10 | J-cp10 | 20 | 0.000 | -0.161 | 0.161 | 0 | 0 | 1.000 | -1.0 | -6.3 | 4.3 | 12 | 8 | 0 | 0.891 |
| practice-eval | c-cp20 | J-cp20 | 20 | -0.100 | -0.301 | 0.077 | 0 | 2 | 0.500 | -0.9 | -6.9 | 5.0 | 11 | 8 | 1 | 0.760 |
| practice-eval | c-cp25 | J-cp25 | 20 | -0.050 | -0.236 | 0.116 | 0 | 1 | 1.000 | 0.8 | -5.1 | 6.7 | 10 | 9 | 1 | 0.929 |
| practice-eval | c-cp50 | J-cp50 | 20 | -0.050 | -0.236 | 0.116 | 0 | 1 | 1.000 | 0.8 | -5.7 | 7.3 | 12 | 8 | 0 | 0.834 |
| practice-eval | c-cp75 | J-cp75 | 20 | 0.050 | -0.116 | 0.236 | 1 | 0 | 1.000 | 3.5 | -2.5 | 9.4 | 8 | 10 | 2 | 0.330 |
| practice-eval | c-cp100 | J-cp100 | 20 | -0.100 | -0.301 | 0.077 | 0 | 2 | 0.500 | 1.3 | -6.4 | 9.0 | 13 | 7 | 0 | 0.777 |

## 4. KB effect by hint kind

Placements whose turn took a KB hint, by kind, and their link rate against the Player's other Placements.

| group | player | games | placements | hinted | bridge | partner | hub | hinted_share | hinted_link_rate | other_link_rate |
|---|---|---|---|---|---|---|---|---|---|---|
| daily | J-daily | 15 | 235 | 0 | 0 | 0 | 0 | 0.000 | – | 0.745 |
| daily | J-practice | 15 | 276 | 16 | 0 | 16 | 0 | 0.058 | 1.000 | 0.735 |
| daily | J-practice-daily | 15 | 254 | 37 | 0 | 36 | 1 | 0.146 | 1.000 | 0.742 |
| daily | c-daily | 15 | 261 | 12 | 0 | 5 | 7 | 0.046 | 0.833 | 0.795 |
| daily | c-practice | 15 | 275 | 54 | 0 | 50 | 4 | 0.196 | 0.981 | 0.810 |
| daily | c-practice-daily | 15 | 336 | 86 | 0 | 67 | 19 | 0.256 | 0.907 | 0.828 |
| practice-eval | J-cp5 | 20 | 246 | 15 | 0 | 9 | 6 | 0.061 | 0.800 | 0.866 |
| practice-eval | J-cp10 | 20 | 281 | 19 | 0 | 19 | 0 | 0.068 | 1.000 | 0.824 |
| practice-eval | J-cp20 | 20 | 314 | 9 | 0 | 7 | 2 | 0.029 | 1.000 | 0.826 |
| practice-eval | J-cp25 | 20 | 302 | 9 | 0 | 9 | 0 | 0.030 | 1.000 | 0.823 |
| practice-eval | J-cp50 | 20 | 294 | 37 | 1 | 35 | 1 | 0.126 | 0.973 | 0.825 |
| practice-eval | J-cp75 | 20 | 288 | 33 | 0 | 33 | 0 | 0.115 | 1.000 | 0.835 |
| practice-eval | J-cp100 | 20 | 286 | 69 | 0 | 68 | 1 | 0.241 | 0.986 | 0.843 |
| practice-eval | c-cp5 | 20 | 326 | 40 | 0 | 12 | 28 | 0.123 | 0.700 | 0.843 |
| practice-eval | c-cp10 | 20 | 261 | 37 | 0 | 24 | 13 | 0.142 | 0.892 | 0.884 |
| practice-eval | c-cp20 | 20 | 295 | 6 | 0 | 4 | 2 | 0.020 | 0.833 | 0.869 |
| practice-eval | c-cp25 | 20 | 318 | 14 | 0 | 9 | 5 | 0.044 | 0.929 | 0.849 |
| practice-eval | c-cp50 | 20 | 310 | 35 | 1 | 22 | 12 | 0.113 | 0.914 | 0.855 |
| practice-eval | c-cp75 | 20 | 357 | 76 | 1 | 51 | 24 | 0.213 | 0.934 | 0.875 |
| practice-eval | c-cp100 | 20 | 312 | 63 | 0 | 54 | 9 | 0.202 | 0.968 | 0.815 |
| practice-train | train-J | 100 | 1416 | 108 | 1 | 81 | 26 | 0.076 | 0.954 | 0.849 |
| practice-train | train-c | 100 | 1340 | 204 | 3 | 137 | 64 | 0.152 | 0.912 | 0.872 |

## 5. Cost and latency (agents)

Per Game: OpenRouter cost (LLM and Jev) and wall time. `filtered_*`: share of Candidates filtered, by reason.

| group | player | games | llm_usd_per_game | jev_usd_per_game | usd_per_game | usd_per_placement | seconds_median | llm_seconds_per_turn | candidates | filtered_share | filtered_on_board | filtered_refused | filtered_duplicate | filtered_format | filtered_kb_invalid |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| daily | J-daily | 15 | 0.0069 | 0.0082 | 0.0151 | 0.0010 | 138.3 | 2.8 | 3300 | 0.045 | 0.007 | 0.032 | 0.000 | 0.006 | 0.000 |
| daily | J-off | 15 | 0.0064 | 0.0081 | 0.0144 | 0.0009 | 139.9 | 2.7 | 3330 | 0.054 | 0.006 | 0.042 | 0.000 | 0.006 | 0.000 |
| daily | J-practice | 15 | 0.0070 | 0.0084 | 0.0154 | 0.0008 | 149.7 | 2.7 | 3700 | 0.059 | 0.013 | 0.041 | 0.000 | 0.002 | 0.003 |
| daily | J-practice-daily | 15 | 0.0074 | 0.0078 | 0.0152 | 0.0009 | 137.5 | 2.8 | 3690 | 0.046 | 0.010 | 0.028 | 0.000 | 0.003 | 0.004 |
| daily | N-list | 11 | 0.0011 | 0.0000 | 0.0011 | 0.0003 | 110.0 | 2.9 | 560 | 0.005 | 0.005 | 0.000 | 0.000 | 0.000 | 0.000 |
| daily | N-off | 11 | 0.0082 | 0.0000 | 0.0082 | 0.0005 | 142.6 | 3.7 | 2950 | 0.013 | 0.006 | 0.000 | 0.001 | 0.006 | 0.000 |
| daily | P | 11 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 103.2 | 0.0 | 37 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| daily | a | 15 | 0.0051 | 0.0000 | 0.0051 | 0.0003 | 130.0 | 1.7 | 386 | 0.262 | 0.179 | 0.080 | 0.000 | 0.003 | 0.000 |
| daily | b | 15 | 0.0079 | 0.0000 | 0.0079 | 0.0003 | 153.3 | 2.1 | 3600 | 0.088 | 0.080 | 0.006 | 0.001 | 0.001 | 0.000 |
| daily | c-daily | 15 | 0.0101 | 0.0000 | 0.0101 | 0.0006 | 148.6 | 3.6 | 3820 | 0.063 | 0.012 | 0.049 | 0.000 | 0.002 | 0.000 |
| daily | c-off | 15 | 0.0083 | 0.0000 | 0.0083 | 0.0006 | 129.3 | 3.6 | 3110 | 0.043 | 0.014 | 0.027 | 0.001 | 0.002 | 0.000 |
| daily | c-practice | 15 | 0.0120 | 0.0000 | 0.0120 | 0.0007 | 146.4 | 3.8 | 4210 | 0.048 | 0.019 | 0.024 | 0.001 | 0.004 | 0.000 |
| daily | c-practice-daily | 15 | 0.0142 | 0.0000 | 0.0142 | 0.0006 | 155.9 | 3.7 | 5100 | 0.049 | 0.016 | 0.029 | 0.001 | 0.002 | 0.000 |
| practice-eval | J-cp5 | 20 | 0.0045 | 0.0046 | 0.0091 | 0.0007 | 54.1 | 2.9 | 3560 | 0.010 | 0.006 | 0.001 | 0.000 | 0.002 | 0.000 |
| practice-eval | J-cp10 | 20 | 0.0058 | 0.0069 | 0.0127 | 0.0009 | 50.2 | 3.0 | 3990 | 0.020 | 0.019 | 0.000 | 0.000 | 0.000 | 0.000 |
| practice-eval | J-cp20 | 20 | 0.0063 | 0.0072 | 0.0135 | 0.0009 | 77.6 | 3.0 | 4530 | 0.021 | 0.017 | 0.001 | 0.000 | 0.002 | 0.000 |
| practice-eval | J-cp25 | 20 | 0.0058 | 0.0069 | 0.0128 | 0.0008 | 62.0 | 3.0 | 4440 | 0.024 | 0.022 | 0.001 | 0.000 | 0.000 | 0.000 |
| practice-eval | J-cp50 | 20 | 0.0061 | 0.0068 | 0.0130 | 0.0009 | 56.3 | 3.0 | 4450 | 0.022 | 0.021 | 0.000 | 0.000 | 0.001 | 0.000 |
| practice-eval | J-cp75 | 20 | 0.0067 | 0.0072 | 0.0138 | 0.0010 | 55.9 | 3.2 | 4540 | 0.016 | 0.011 | 0.003 | 0.001 | 0.001 | 0.000 |
| practice-eval | J-cp100 | 20 | 0.0056 | 0.0059 | 0.0114 | 0.0008 | 52.8 | 2.8 | 4070 | 0.009 | 0.008 | 0.000 | 0.001 | 0.001 | 0.000 |
| practice-eval | J-off | 20 | 0.0045 | 0.0057 | 0.0102 | 0.0008 | 44.9 | 2.8 | 3490 | 0.016 | 0.013 | 0.003 | 0.000 | 0.000 | 0.000 |
| practice-eval | a | 20 | 0.0064 | 0.0000 | 0.0064 | 0.0003 | 57.0 | 1.8 | 597 | 0.255 | 0.233 | 0.022 | 0.000 | 0.000 | 0.000 |
| practice-eval | b | 20 | 0.0062 | 0.0000 | 0.0062 | 0.0003 | 54.6 | 2.2 | 3810 | 0.068 | 0.067 | 0.000 | 0.001 | 0.000 | 0.000 |
| practice-eval | c-cp5 | 20 | 0.0096 | 0.0000 | 0.0096 | 0.0006 | 79.5 | 3.9 | 4890 | 0.029 | 0.027 | 0.000 | 0.001 | 0.001 | 0.000 |
| practice-eval | c-cp10 | 20 | 0.0069 | 0.0000 | 0.0069 | 0.0005 | 62.9 | 3.7 | 3790 | 0.016 | 0.013 | 0.000 | 0.002 | 0.001 | 0.000 |
| practice-eval | c-cp20 | 20 | 0.0094 | 0.0000 | 0.0094 | 0.0006 | 36.8 | 3.8 | 4420 | 0.034 | 0.032 | 0.000 | 0.001 | 0.001 | 0.000 |
| practice-eval | c-cp25 | 20 | 0.0086 | 0.0000 | 0.0086 | 0.0005 | 102.3 | 3.7 | 4550 | 0.040 | 0.037 | 0.001 | 0.001 | 0.002 | 0.000 |
| practice-eval | c-cp50 | 20 | 0.0084 | 0.0000 | 0.0084 | 0.0005 | 53.2 | 3.5 | 4330 | 0.039 | 0.028 | 0.008 | 0.002 | 0.001 | 0.000 |
| practice-eval | c-cp75 | 20 | 0.0116 | 0.0000 | 0.0116 | 0.0007 | 63.2 | 4.0 | 5550 | 0.027 | 0.022 | 0.001 | 0.001 | 0.003 | 0.000 |
| practice-eval | c-cp100 | 20 | 0.0102 | 0.0000 | 0.0102 | 0.0007 | 38.6 | 3.9 | 4740 | 0.035 | 0.031 | 0.001 | 0.001 | 0.002 | 0.000 |
| practice-eval | c-off | 20 | 0.0079 | 0.0000 | 0.0079 | 0.0005 | 47.0 | 3.6 | 4160 | 0.026 | 0.023 | 0.000 | 0.000 | 0.003 | 0.000 |
| practice-train | train-J | 100 | 0.0063 | 0.0074 | 0.0137 | 0.0010 | 30.2 | 3.0 | 20450 | 0.022 | 0.018 | 0.002 | 0.000 | 0.002 | 0.000 |
| practice-train | train-c | 100 | 0.0080 | 0.0000 | 0.0080 | 0.0006 | 51.9 | 3.7 | 19540 | 0.023 | 0.018 | 0.002 | 0.001 | 0.002 | 0.000 |

## 6. Learning curves: warm-up (Practice-eval)

Mean Placements (unsolved at the Budget) and solve rate by Warm-up Checkpoint; 0 is KB off. Bands: 95% t-interval and Wilson interval.

![6-warmup-curve](6-warmup-curve.png)

<details><summary>Table</summary>

| generator | checkpoint | games | placements_mean | placements_low | placements_high | solve_rate | solve_low | solve_high |
|---|---|---|---|---|---|---|---|---|
| c | 0 | 20 | 15.2 | 9.4 | 21.1 | 1.000 | 0.839 | 1.000 |
| c | 5 | 20 | 16.3 | 10.8 | 21.8 | 0.950 | 0.764 | 0.991 |
| c | 10 | 20 | 13.1 | 9.0 | 17.1 | 1.000 | 0.839 | 1.000 |
| c | 20 | 20 | 14.8 | 8.2 | 21.3 | 0.900 | 0.699 | 0.972 |
| c | 25 | 20 | 15.9 | 10.4 | 21.4 | 0.950 | 0.764 | 0.991 |
| c | 50 | 20 | 15.5 | 9.6 | 21.4 | 0.950 | 0.764 | 0.991 |
| c | 75 | 20 | 17.9 | 11.5 | 24.2 | 1.000 | 0.839 | 1.000 |
| c | 100 | 20 | 15.6 | 8.4 | 22.8 | 0.900 | 0.699 | 0.972 |
| J | 0 | 20 | 12.4 | 7.6 | 17.3 | 0.950 | 0.764 | 0.991 |
| J | 5 | 20 | 12.3 | 8.9 | 15.7 | 1.000 | 0.839 | 1.000 |
| J | 10 | 20 | 14.1 | 9.2 | 18.9 | 1.000 | 0.839 | 1.000 |
| J | 20 | 20 | 15.7 | 11.1 | 20.3 | 1.000 | 0.839 | 1.000 |
| J | 25 | 20 | 15.1 | 10.9 | 19.3 | 1.000 | 0.839 | 1.000 |
| J | 50 | 20 | 14.7 | 10.1 | 19.3 | 1.000 | 0.839 | 1.000 |
| J | 75 | 20 | 14.4 | 9.2 | 19.6 | 0.950 | 0.764 | 0.991 |
| J | 100 | 20 | 14.3 | 10.5 | 18.1 | 1.000 | 0.839 | 1.000 |

</details>

## 6. Learning curves: Dailies

Each KB Player's running mean Placements over the Dailies, with the human for reference.

![6-daily-curve](6-daily-curve.png)

<details><summary>Table</summary>

| player | daily | placements | solved | running_mean |
|---|---|---|---|---|
| J-daily | 1011 | 25 | True | 25.0 |
| J-daily | 1012 | 48 | False | 36.5 |
| J-daily | 1013 | 7 | True | 26.7 |
| J-daily | 1015 | 7 | True | 21.8 |
| J-daily | 1016 | 14 | True | 20.2 |
| J-daily | 1017 | 8 | True | 18.2 |
| J-daily | 1020 | 11 | True | 17.1 |
| J-daily | 1021 | 11 | True | 16.4 |
| J-daily | 1022 | 5 | True | 15.1 |
| J-daily | 1023 | 11 | True | 14.7 |
| J-daily | 1024 | 8 | True | 14.1 |
| J-daily | 1025 | 11 | True | 13.8 |
| J-daily | 1026 | 12 | True | 13.7 |
| J-daily | 1027 | 48 | False | 16.1 |
| J-daily | 1028 | 9 | True | 15.7 |
| J-off | 1011 | 20 | True | 20.0 |
| J-off | 1012 | 48 | False | 34.0 |
| J-off | 1013 | 8 | True | 25.3 |
| J-off | 1015 | 4 | True | 20.0 |
| J-off | 1016 | 7 | True | 17.4 |
| J-off | 1017 | 21 | True | 18.0 |
| J-off | 1020 | 20 | True | 18.3 |
| J-off | 1021 | 6 | True | 16.8 |
| J-off | 1022 | 8 | True | 15.8 |
| J-off | 1023 | 15 | True | 15.7 |
| J-off | 1024 | 7 | True | 14.9 |
| J-off | 1025 | 21 | True | 15.4 |
| J-off | 1026 | 9 | True | 14.9 |
| J-off | 1027 | 48 | False | 17.3 |
| J-off | 1028 | 3 | True | 16.3 |
| J-practice | 1011 | 8 | True | 8.0 |
| J-practice | 1012 | 17 | True | 12.5 |
| J-practice | 1013 | 25 | True | 16.7 |
| J-practice | 1015 | 7 | True | 14.2 |
| J-practice | 1016 | 8 | True | 13.0 |
| J-practice | 1017 | 9 | True | 12.3 |
| J-practice | 1020 | 24 | True | 14.0 |
| J-practice | 1021 | 4 | True | 12.8 |
| J-practice | 1022 | 11 | True | 12.6 |
| J-practice | 1023 | 15 | True | 12.8 |
| J-practice | 1024 | 20 | True | 13.5 |
| J-practice | 1025 | 48 | False | 16.3 |
| J-practice | 1026 | 15 | True | 16.2 |
| J-practice | 1027 | 48 | False | 18.5 |
| J-practice | 1028 | 17 | True | 18.4 |
| J-practice-daily | 1011 | 7 | True | 7.0 |
| J-practice-daily | 1012 | 30 | True | 18.5 |
| J-practice-daily | 1013 | 15 | True | 17.3 |
| J-practice-daily | 1015 | 48 | False | 25.0 |
| J-practice-daily | 1016 | 7 | True | 21.4 |
| J-practice-daily | 1017 | 12 | True | 19.8 |
| J-practice-daily | 1020 | 19 | True | 19.7 |
| J-practice-daily | 1021 | 6 | True | 18.0 |
| J-practice-daily | 1022 | 3 | True | 16.3 |
| J-practice-daily | 1023 | 11 | True | 15.8 |
| J-practice-daily | 1024 | 6 | True | 14.9 |
| J-practice-daily | 1025 | 8 | True | 14.3 |
| J-practice-daily | 1026 | 14 | True | 14.3 |
| J-practice-daily | 1027 | 48 | False | 16.7 |
| J-practice-daily | 1028 | 20 | True | 16.9 |
| c-daily | 1011 | 6 | True | 6.0 |
| c-daily | 1012 | 5 | True | 5.5 |
| c-daily | 1013 | 37 | True | 16.0 |
| c-daily | 1015 | 19 | True | 16.8 |
| c-daily | 1016 | 10 | True | 15.4 |
| c-daily | 1017 | 48 | False | 20.8 |
| c-daily | 1020 | 13 | True | 19.7 |
| c-daily | 1021 | 4 | True | 17.8 |
| c-daily | 1022 | 9 | True | 16.8 |
| c-daily | 1023 | 9 | True | 16.0 |
| c-daily | 1024 | 12 | True | 15.6 |
| c-daily | 1025 | 19 | True | 15.9 |
| c-daily | 1026 | 9 | True | 15.4 |
| c-daily | 1027 | 48 | False | 17.7 |
| c-daily | 1028 | 13 | True | 17.4 |
| c-off | 1011 | 9 | True | 9.0 |
| c-off | 1012 | 29 | True | 19.0 |
| c-off | 1013 | 14 | True | 17.3 |
| c-off | 1015 | 6 | True | 14.5 |
| c-off | 1016 | 5 | True | 12.6 |
| c-off | 1017 | 10 | True | 12.2 |
| c-off | 1020 | 8 | True | 11.6 |
| c-off | 1021 | 4 | True | 10.6 |
| c-off | 1022 | 5 | True | 10.0 |
| c-off | 1023 | 7 | True | 9.7 |
| c-off | 1024 | 6 | True | 9.4 |
| c-off | 1025 | 48 | False | 12.6 |
| c-off | 1026 | 4 | True | 11.9 |
| c-off | 1027 | 48 | False | 14.5 |
| c-off | 1028 | 11 | True | 14.3 |
| c-practice | 1011 | 10 | True | 10.0 |
| c-practice | 1012 | 48 | False | 29.0 |
| c-practice | 1013 | 24 | True | 27.3 |
| c-practice | 1015 | 4 | True | 21.5 |
| c-practice | 1016 | 5 | True | 18.2 |
| c-practice | 1017 | 20 | True | 18.5 |
| c-practice | 1020 | 10 | True | 17.3 |
| c-practice | 1021 | 4 | True | 15.6 |
| c-practice | 1022 | 16 | True | 15.7 |
| c-practice | 1023 | 8 | True | 14.9 |
| c-practice | 1024 | 6 | True | 14.1 |
| c-practice | 1025 | 48 | False | 16.9 |
| c-practice | 1026 | 13 | True | 16.6 |
| c-practice | 1027 | 42 | True | 18.4 |
| c-practice | 1028 | 17 | True | 18.3 |
| c-practice-daily | 1011 | 16 | True | 16.0 |
| c-practice-daily | 1012 | 43 | True | 29.5 |
| c-practice-daily | 1013 | 11 | True | 23.3 |
| c-practice-daily | 1015 | 16 | True | 21.5 |
| c-practice-daily | 1016 | 43 | True | 25.8 |
| c-practice-daily | 1017 | 14 | True | 23.8 |
| c-practice-daily | 1020 | 45 | True | 26.9 |
| c-practice-daily | 1021 | 5 | True | 24.1 |
| c-practice-daily | 1022 | 13 | True | 22.9 |
| c-practice-daily | 1023 | 16 | True | 22.2 |
| c-practice-daily | 1024 | 8 | True | 20.9 |
| c-practice-daily | 1025 | 22 | True | 21.0 |
| c-practice-daily | 1026 | 26 | True | 21.4 |
| c-practice-daily | 1027 | 48 | False | 23.3 |
| c-practice-daily | 1028 | 10 | True | 22.4 |
| human | 1011 | 6 | True | 6.0 |
| human | 1012 | 30 | True | 18.0 |
| human | 1013 | 11 | True | 15.7 |
| human | 1015 | 17 | True | 16.0 |
| human | 1016 | 17 | True | 16.2 |
| human | 1017 | 5 | True | 14.3 |
| human | 1020 | 15 | True | 14.4 |
| human | 1021 | 7 | True | 13.5 |
| human | 1022 | 3 | True | 12.3 |
| human | 1023 | 19 | True | 13.0 |
| human | 1024 | 7 | True | 12.5 |
| human | 1025 | 5 | True | 11.8 |
| human | 1026 | 3 | True | 11.2 |
| human | 1027 | 6 | True | 10.8 |
| human | 1028 | 10 | True | 10.7 |

</details>

## 7. Failure cases

Unsolved Roster agent Games, one of each way to fail in turn; each Board as it ended.

![7-failure-cases](boards/daily-1012-J-off.png)
![7-failure-cases](boards/daily-1012-J-daily.png)
![7-failure-cases](boards/daily-1012-c-practice.png)
![7-failure-cases](boards/daily-1012-a.png)
![7-failure-cases](boards/daily-1015-J-practice-daily.png)
![7-failure-cases](boards/daily-1013-b.png)

<details><summary>Table</summary>

| player | unit | pair | outcome | placements | board | trace |
|---|---|---|---|---|---|---|
| J-off | 1012 | fortune → print | game-cap-lost | 48 | daily-1012-J-off | daily/1012/J-off/trace.jsonl |
| J-daily | 1012 | fortune → print | budget-lost | 48 | daily-1012-J-daily | daily/1012/J-daily/trace.jsonl |
| c-practice | 1012 | fortune → print | game-cap-lost | 48 | daily-1012-c-practice | daily/1012/c-practice/trace.jsonl |
| a | 1012 | fortune → print | budget-lost | 48 | daily-1012-a | daily/1012/a/trace.jsonl |
| J-practice-daily | 1015 | coast → due | game-cap-lost | 48 | daily-1015-J-practice-daily | daily/1015/J-practice-daily/trace.jsonl |
| b | 1013 | glad → figure | budget-lost | 48 | daily-1013-b | daily/1013/b/trace.jsonl |

</details>

## 8. Calibration

Forecast that the placed word Links to an Anchor word, binned, against how often it did (Pair Score ≥ 0.3995). On the diagonal is well calibrated.

![8-calibration](8-calibration.png)

<details><summary>Table</summary>

| generator | bin_low | bin_high | forecasts | predicted_mean | linked_rate |
|---|---|---|---|---|---|
| c | 0.0 | 0.1 | 334 | 0.1 | 0.003 |
| c | 0.1 | 0.2 | 1402 | 0.1 | 0.006 |
| c | 0.2 | 0.3 | 1237 | 0.2 | 0.016 |
| c | 0.3 | 0.4 | 898 | 0.3 | 0.069 |
| c | 0.4 | 0.5 | 839 | 0.4 | 0.133 |
| c | 0.5 | 0.6 | 1189 | 0.5 | 0.265 |
| c | 0.6 | 0.7 | 1046 | 0.6 | 0.448 |
| c | 0.7 | 0.8 | 1290 | 0.7 | 0.557 |
| c | 0.8 | 0.9 | 1111 | 0.8 | 0.713 |
| c | 0.9 | 1.0 | 294 | 0.9 | 0.837 |
| J | 0.0 | 0.1 | 2665 | 0.0 | 0.013 |
| J | 0.1 | 0.2 | 480 | 0.2 | 0.042 |
| J | 0.2 | 0.3 | 554 | 0.2 | 0.063 |
| J | 0.3 | 0.4 | 1081 | 0.4 | 0.123 |
| J | 0.4 | 0.5 | 277 | 0.4 | 0.195 |
| J | 0.5 | 0.6 | 897 | 0.6 | 0.246 |
| J | 0.6 | 0.7 | 726 | 0.6 | 0.384 |
| J | 0.7 | 0.8 | 288 | 0.7 | 0.500 |
| J | 0.8 | 0.9 | 893 | 0.8 | 0.630 |
| J | 0.9 | 1.0 | 1039 | 1.0 | 0.914 |

</details>

## 9. Repeat check: Placements per rep

The Pilot's repeat check (spec §7): trial Players replaying the same Pair Set pairs, each pair on its own cookie. Placements per rep (each replay of the pair) in play order; unsolved at the Placement Budget.

| player | pair | reps | won | placements | mean | sd |
|---|---|---|---|---|---|---|
| pilot-a | disability/memory | 5 | 5 | 7, 7, 4, 6, 10 | 6.8 | 2.2 |
| pilot-a | desperate/technique | 5 | 2 | 48, 48, 36, 42, 48 | 44.4 | 5.4 |
| pilot-a | concept/low | 5 | 4 | 29, 48, 12, 17, 15 | 24.2 | 14.8 |
| pilot-b | disability/memory | 5 | 5 | 4, 3, 4, 3, 4 | 3.6 | 0.5 |
| pilot-b | desperate/technique | 5 | 4 | 33, 20, 23, 37, 48 | 32.2 | 11.3 |
| pilot-b | concept/low | 5 | 4 | 48, 39, 15, 14, 20 | 27.2 | 15.4 |

## 9. Repeat check: variance split

`within`: mean within-pair variance of Placements, i.e. the model's sampling; `between`: variance of the pair means; `sampling_share` = within / total. The rest of the spread is pair difficulty.

| player | run | games | pairs | within | between | total | sampling_share |
|---|---|---|---|---|---|---|---|
| pilot-a | trials/pilot-a/20261118T215531Z | 15 | 3 | 84.1 | 354.1 | 325.0 | 0.259 |
| pilot-b | trials/pilot-b/20261118T200546Z | 15 | 3 | 121.2 | 233.3 | 270.6 | 0.448 |

## Audit runs

No audit Games in the Traces.

