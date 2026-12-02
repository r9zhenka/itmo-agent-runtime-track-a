# Post-hoc score revision

B5.4 only, evaluated uniformly across all nine attempts. Collector manifests remain original; scores use separate evaluation fingerprint `b96805ae6e12b1ea8f17f83691d03cf196c7acaf90ed9994fb3a1db194dd6433`. Original matrix: original-matrix.json.

# Benchmark campaign

Status: **complete**. Provenance: **live**.

This contains live-model quality evidence; partial coverage and failures remain visible.

Expected: 39 tasks × 3 repeats per pair. Observed: 351 attempts across 3 pair(s).

Reported tokens: **6290231**. Usage uncertain for **26** attempts; reported totals do not include unreported provider charges.

## BAF × pair

Cells show passed/observed, observed success rate, and coverage observed/expected. Missing attempts are not silently dropped.

| BAF | custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017 | custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017 | custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017 |
|---|---|---|---|
| B1 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 |
| B2 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 |
| B3 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 | 9/12 (75.0%); coverage 12/12 |
| B4 | 11/12 (91.7%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 | 7/12 (58.3%); coverage 12/12 |
| B5 | 12/12 (100.0%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 |
| B6 | 11/12 (91.7%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 | 9/12 (75.0%); coverage 12/12 |
| B7 | 6/12 (50.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 |
| B8 | 12/12 (100.0%); coverage 12/12 | 12/12 (100.0%); coverage 12/12 | 11/12 (91.7%); coverage 12/12 |
| B9 | 9/9 (100.0%); coverage 9/9 | 9/9 (100.0%); coverage 9/9 | 9/9 (100.0%); coverage 9/9 |
| C1 | 2/3 (66.7%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 |
| C2 | 3/3 (100.0%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 | 2/3 (66.7%); coverage 3/3 |
| C3 | 1/3 (33.3%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 |
| C4 | 3/3 (100.0%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 | 3/3 (100.0%); coverage 3/3 |

## custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017

Provider: `live`; model: `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Passed 106/117; missing 0/117.

| Group | Pass rate | Repeat rates (coverage) | Spread σ / range | Reported tokens | Unknown usage runs | Duration median / p95, s |
|---|---|---|---|---:|---:|---|
| B1 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 138451 | 0 | 48.863 / 86.570 |
| B2 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 154831 | 0 | 69.664 / 291.684 |
| B3 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 124436 | 0 | 70.229 / 239.742 |
| B4 | 91.7% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 75.0% (4/4) | 11.8 / 25.0 pp; n=3 | 237810 | 0 | 100.653 / 407.700 |
| B5 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 93601 | 0 | 53.438 / 81.046 |
| B6 | 91.7% | #1: 100.0% (4/4); #2: 75.0% (4/4); #3: 100.0% (4/4) | 11.8 / 25.0 pp; n=3 | 175618 | 1 | 119.599 / 246.861 |
| B7 | 50.0% | #1: 50.0% (4/4); #2: 50.0% (4/4); #3: 50.0% (4/4) | 0.0 / 0.0 pp; n=3 | 40804 | 6 | 44.834 / 72.179 |
| B8 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 167629 | 0 | 102.855 / 142.789 |
| B9 | 100.0% | #1: 100.0% (3/3); #2: 100.0% (3/3); #3: 100.0% (3/3) | 0.0 / 0.0 pp; n=3 | 71734 | 0 | 69.674 / 89.175 |
| C1 | 66.7% | #1: 0.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 47.1 / 100.0 pp; n=3 | 33954 | 0 | 109.182 / 125.147 |
| C2 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 27837 | 0 | 114.026 / 126.599 |
| C3 | 33.3% | #1: 100.0% (1/1); #2: 0.0% (1/1); #3: 0.0% (1/1) | 47.1 / 100.0 pp; n=3 | 65325 | 2 | 130.684 / 465.550 |
| C4 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 31675 | 0 | 97.936 / 99.299 |

### Per-task results

| Task | Passed / observed / expected | Failed | Missing | Reported tokens | Duration median / p95, s |
|---|---|---:|---:|---:|---|
| B1.1 | 3 / 3 / 3 | 0 | 0 | 12372 | 36.036 / 45.376 |
| B1.2 | 3 / 3 / 3 | 0 | 0 | 46419 | 47.637 / 54.931 |
| B1.3 | 3 / 3 / 3 | 0 | 0 | 62150 | 63.149 / 86.570 |
| B1.4 | 3 / 3 / 3 | 0 | 0 | 17510 | 57.709 / 59.161 |
| B2.1 | 3 / 3 / 3 | 0 | 0 | 14733 | 33.904 / 40.243 |
| B2.2 | 3 / 3 / 3 | 0 | 0 | 91747 | 184.635 / 291.684 |
| B2.3 | 3 / 3 / 3 | 0 | 0 | 19460 | 45.360 / 78.460 |
| B2.4 | 3 / 3 / 3 | 0 | 0 | 28891 | 75.185 / 77.154 |
| B3.1 | 3 / 3 / 3 | 0 | 0 | 15050 | 41.453 / 69.038 |
| B3.2 | 3 / 3 / 3 | 0 | 0 | 13888 | 46.277 / 51.381 |
| B3.3 | 3 / 3 / 3 | 0 | 0 | 57684 | 104.125 / 239.742 |
| B3.4 | 3 / 3 / 3 | 0 | 0 | 37814 | 95.486 / 126.551 |
| B4.1 | 3 / 3 / 3 | 0 | 0 | 39788 | 71.372 / 153.114 |
| B4.2 | 3 / 3 / 3 | 0 | 0 | 43649 | 115.395 / 185.429 |
| B4.3 | 3 / 3 / 3 | 0 | 0 | 37194 | 73.446 / 169.170 |
| B4.4 | 2 / 3 / 3 | 1 | 0 | 117179 | 104.644 / 407.700 |
| B5.1 | 3 / 3 / 3 | 0 | 0 | 19956 | 47.756 / 64.390 |
| B5.2 | 3 / 3 / 3 | 0 | 0 | 26312 | 52.527 / 56.699 |
| B5.3 | 3 / 3 / 3 | 0 | 0 | 20551 | 51.716 / 58.917 |
| B5.4 | 3 / 3 / 3 | 0 | 0 | 26782 | 67.454 / 81.046 |
| B6.1 | 3 / 3 / 3 | 0 | 0 | 31956 | 99.031 / 108.375 |
| B6.2 | 3 / 3 / 3 | 0 | 0 | 59293 | 200.188 / 246.861 |
| B6.3 | 2 / 3 / 3 | 1 | 0 | 45041 | 198.763 / 236.841 |
| B6.4 | 3 / 3 / 3 | 0 | 0 | 39328 | 106.392 / 114.791 |
| B7.1 | 3 / 3 / 3 | 0 | 0 | 15029 | 51.599 / 52.156 |
| B7.2 | 0 / 3 / 3 | 3 | 0 | 9670 | 41.054 / 72.179 |
| B7.3 | 0 / 3 / 3 | 3 | 0 | 0 | 2.681 / 2.751 |
| B7.4 | 3 / 3 / 3 | 0 | 0 | 16105 | 53.773 / 54.025 |
| B8.1 | 3 / 3 / 3 | 0 | 0 | 45949 | 122.612 / 132.456 |
| B8.2 | 3 / 3 / 3 | 0 | 0 | 56931 | 113.915 / 142.789 |
| B8.3 | 3 / 3 / 3 | 0 | 0 | 38141 | 89.246 / 99.766 |
| B8.4 | 3 / 3 / 3 | 0 | 0 | 26608 | 78.372 / 105.944 |
| B9.1 | 3 / 3 / 3 | 0 | 0 | 24562 | 59.677 / 74.404 |
| B9.2 | 3 / 3 / 3 | 0 | 0 | 26852 | 72.420 / 89.175 |
| B9.3 | 3 / 3 / 3 | 0 | 0 | 20320 | 69.674 / 71.262 |
| C1 | 2 / 3 / 3 | 1 | 0 | 33954 | 109.182 / 125.147 |
| C2 | 3 / 3 / 3 | 0 | 0 | 27837 | 114.026 / 126.599 |
| C3 | 1 / 3 / 3 | 2 | 0 | 65325 | 130.684 / 465.550 |
| C4 | 3 / 3 / 3 | 0 | 0 | 31675 | 97.936 / 99.299 |

### Failed attempts

| Task | Repeat | Error kind | Reason |
|---|---:|---|---|
| B6.3 | 2 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B7.2 | 3 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B7.2 | 2 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B7.2 | 1 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B7.3 | 2 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B7.3 | 1 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B7.3 | 3 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B4.4 | 3 | step_limit | {"kind": "step_limit", "message": "Tool-step budget exhausted"} |
| C1 | 1 | checker/unclassified | Regression tests were not observed passing |
| C3 | 2 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| C3 | 3 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |

## custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017

Provider: `live`; model: `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Passed 114/117; missing 0/117.

| Group | Pass rate | Repeat rates (coverage) | Spread σ / range | Reported tokens | Unknown usage runs | Duration median / p95, s |
|---|---|---|---|---:|---:|---|
| B1 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 138298 | 0 | 76.022 / 172.915 |
| B2 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 187221 | 0 | 119.198 / 253.161 |
| B3 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 144834 | 0 | 120.884 / 274.596 |
| B4 | 91.7% | #1: 100.0% (4/4); #2: 75.0% (4/4); #3: 100.0% (4/4) | 11.8 / 25.0 pp; n=3 | 201017 | 1 | 154.675 / 218.590 |
| B5 | 91.7% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 75.0% (4/4) | 11.8 / 25.0 pp; n=3 | 113932 | 0 | 83.056 / 161.129 |
| B6 | 91.7% | #1: 75.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 11.8 / 25.0 pp; n=3 | 241639 | 1 | 150.119 / 372.185 |
| B7 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 133604 | 0 | 108.871 / 181.276 |
| B8 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 196259 | 0 | 123.770 / 207.696 |
| B9 | 100.0% | #1: 100.0% (3/3); #2: 100.0% (3/3); #3: 100.0% (3/3) | 0.0 / 0.0 pp; n=3 | 81097 | 0 | 64.360 / 84.574 |
| C1 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 44160 | 0 | 89.182 / 111.774 |
| C2 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 75127 | 0 | 124.858 / 161.346 |
| C3 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 160181 | 0 | 226.231 / 286.371 |
| C4 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 42347 | 0 | 81.918 / 83.739 |

### Per-task results

| Task | Passed / observed / expected | Failed | Missing | Reported tokens | Duration median / p95, s |
|---|---|---:|---:|---:|---|
| B1.1 | 3 / 3 / 3 | 0 | 0 | 15891 | 56.325 / 79.485 |
| B1.2 | 3 / 3 / 3 | 0 | 0 | 29770 | 53.578 / 69.348 |
| B1.3 | 3 / 3 / 3 | 0 | 0 | 72335 | 113.355 / 172.915 |
| B1.4 | 3 / 3 / 3 | 0 | 0 | 20302 | 82.133 / 94.812 |
| B2.1 | 3 / 3 / 3 | 0 | 0 | 33475 | 108.180 / 128.593 |
| B2.2 | 3 / 3 / 3 | 0 | 0 | 93290 | 246.167 / 253.161 |
| B2.3 | 3 / 3 / 3 | 0 | 0 | 32995 | 115.957 / 129.751 |
| B2.4 | 3 / 3 / 3 | 0 | 0 | 27461 | 95.871 / 122.439 |
| B3.1 | 3 / 3 / 3 | 0 | 0 | 23939 | 100.251 / 121.769 |
| B3.2 | 3 / 3 / 3 | 0 | 0 | 35931 | 141.918 / 142.055 |
| B3.3 | 3 / 3 / 3 | 0 | 0 | 56626 | 201.907 / 274.596 |
| B3.4 | 3 / 3 / 3 | 0 | 0 | 28338 | 110.150 / 128.100 |
| B4.1 | 3 / 3 / 3 | 0 | 0 | 45446 | 150.986 / 193.624 |
| B4.2 | 2 / 3 / 3 | 1 | 0 | 50439 | 124.827 / 187.188 |
| B4.3 | 3 / 3 / 3 | 0 | 0 | 39875 | 149.271 / 158.746 |
| B4.4 | 3 / 3 / 3 | 0 | 0 | 65257 | 195.093 / 218.590 |
| B5.1 | 3 / 3 / 3 | 0 | 0 | 24719 | 87.963 / 108.503 |
| B5.2 | 3 / 3 / 3 | 0 | 0 | 42756 | 104.857 / 161.129 |
| B5.3 | 3 / 3 / 3 | 0 | 0 | 19304 | 76.005 / 86.354 |
| B5.4 | 2 / 3 / 3 | 1 | 0 | 27153 | 72.681 / 79.759 |
| B6.1 | 3 / 3 / 3 | 0 | 0 | 34285 | 120.008 / 132.580 |
| B6.2 | 2 / 3 / 3 | 1 | 0 | 73315 | 209.348 / 330.166 |
| B6.3 | 3 / 3 / 3 | 0 | 0 | 85825 | 176.320 / 372.185 |
| B6.4 | 3 / 3 / 3 | 0 | 0 | 48214 | 102.093 / 150.033 |
| B7.1 | 3 / 3 / 3 | 0 | 0 | 28973 | 83.163 / 105.095 |
| B7.2 | 3 / 3 / 3 | 0 | 0 | 36860 | 139.817 / 151.025 |
| B7.3 | 3 / 3 / 3 | 0 | 0 | 45181 | 118.911 / 181.276 |
| B7.4 | 3 / 3 / 3 | 0 | 0 | 22590 | 65.384 / 69.089 |
| B8.1 | 3 / 3 / 3 | 0 | 0 | 42319 | 142.164 / 145.876 |
| B8.2 | 3 / 3 / 3 | 0 | 0 | 65676 | 142.326 / 207.696 |
| B8.3 | 3 / 3 / 3 | 0 | 0 | 47197 | 107.461 / 145.092 |
| B8.4 | 3 / 3 / 3 | 0 | 0 | 41067 | 92.227 / 99.227 |
| B9.1 | 3 / 3 / 3 | 0 | 0 | 28938 | 74.252 / 84.574 |
| B9.2 | 3 / 3 / 3 | 0 | 0 | 28159 | 64.360 / 70.352 |
| B9.3 | 3 / 3 / 3 | 0 | 0 | 24000 | 55.712 / 58.576 |
| C1 | 3 / 3 / 3 | 0 | 0 | 44160 | 89.182 / 111.774 |
| C2 | 3 / 3 / 3 | 0 | 0 | 75127 | 124.858 / 161.346 |
| C3 | 3 / 3 / 3 | 0 | 0 | 160181 | 226.231 / 286.371 |
| C4 | 3 / 3 / 3 | 0 | 0 | 42347 | 81.918 / 83.739 |

### Failed attempts

| Task | Repeat | Error kind | Reason |
|---|---:|---|---|
| B4.2 | 2 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B6.2 | 1 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B5.4 | 3 | checker/unclassified | Probe exit and streams were not observed |

## custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017

Provider: `live`; model: `deepseek-ai/DeepSeek-V4.1-Flash-1017`. Passed 102/117; missing 0/117.

| Group | Pass rate | Repeat rates (coverage) | Spread σ / range | Reported tokens | Unknown usage runs | Duration median / p95, s |
|---|---|---|---|---:|---:|---|
| B1 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 275884 | 0 | 102.542 / 197.244 |
| B2 | 91.7% | #1: 75.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 11.8 / 25.0 pp; n=3 | 262416 | 1 | 90.262 / 341.457 |
| B3 | 75.0% | #1: 75.0% (4/4); #2: 75.0% (4/4); #3: 75.0% (4/4) | 0.0 / 0.0 pp; n=3 | 308904 | 3 | 174.410 / 248.824 |
| B4 | 58.3% | #1: 50.0% (4/4); #2: 75.0% (4/4); #3: 50.0% (4/4) | 11.8 / 25.0 pp; n=3 | 292036 | 5 | 269.659 / 902.330 |
| B5 | 91.7% | #1: 100.0% (4/4); #2: 75.0% (4/4); #3: 100.0% (4/4) | 11.8 / 25.0 pp; n=3 | 196429 | 1 | 117.225 / 215.724 |
| B6 | 75.0% | #1: 100.0% (4/4); #2: 75.0% (4/4); #3: 50.0% (4/4) | 20.4 / 50.0 pp; n=3 | 425867 | 3 | 305.740 / 504.662 |
| B7 | 100.0% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 100.0% (4/4) | 0.0 / 0.0 pp; n=3 | 309857 | 0 | 149.815 / 501.421 |
| B8 | 91.7% | #1: 100.0% (4/4); #2: 100.0% (4/4); #3: 75.0% (4/4) | 11.8 / 25.0 pp; n=3 | 424949 | 1 | 241.682 / 362.875 |
| B9 | 100.0% | #1: 100.0% (3/3); #2: 100.0% (3/3); #3: 100.0% (3/3) | 0.0 / 0.0 pp; n=3 | 155219 | 0 | 111.068 / 163.196 |
| C1 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 83039 | 0 | 113.982 / 232.205 |
| C2 | 66.7% | #1: 0.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 47.1 / 100.0 pp; n=3 | 68493 | 1 | 111.247 / 249.984 |
| C3 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 268934 | 0 | 405.294 / 406.095 |
| C4 | 100.0% | #1: 100.0% (1/1); #2: 100.0% (1/1); #3: 100.0% (1/1) | 0.0 / 0.0 pp; n=3 | 94783 | 0 | 106.741 / 236.872 |

### Per-task results

| Task | Passed / observed / expected | Failed | Missing | Reported tokens | Duration median / p95, s |
|---|---|---:|---:|---:|---|
| B1.1 | 3 / 3 / 3 | 0 | 0 | 59121 | 113.685 / 120.380 |
| B1.2 | 3 / 3 / 3 | 0 | 0 | 59537 | 59.740 / 59.792 |
| B1.3 | 3 / 3 / 3 | 0 | 0 | 111348 | 91.398 / 138.113 |
| B1.4 | 3 / 3 / 3 | 0 | 0 | 45878 | 148.322 / 197.244 |
| B2.1 | 3 / 3 / 3 | 0 | 0 | 31005 | 55.872 / 60.460 |
| B2.2 | 2 / 3 / 3 | 1 | 0 | 129517 | 195.392 / 341.457 |
| B2.3 | 3 / 3 / 3 | 0 | 0 | 35725 | 80.466 / 84.331 |
| B2.4 | 3 / 3 / 3 | 0 | 0 | 66169 | 133.285 / 331.492 |
| B3.1 | 3 / 3 / 3 | 0 | 0 | 31822 | 72.835 / 78.509 |
| B3.2 | 2 / 3 / 3 | 1 | 0 | 116223 | 124.149 / 174.410 |
| B3.3 | 1 / 3 / 3 | 2 | 0 | 88014 | 181.341 / 181.341 |
| B3.4 | 3 / 3 / 3 | 0 | 0 | 72845 | 211.543 / 248.824 |
| B4.1 | 2 / 3 / 3 | 1 | 0 | 49208 | 167.435 / 902.330 |
| B4.2 | 0 / 3 / 3 | 3 | 0 | 36342 | 254.501 / 901.690 |
| B4.3 | 2 / 3 / 3 | 1 | 0 | 73766 | 185.195 / 315.827 |
| B4.4 | 3 / 3 / 3 | 0 | 0 | 132720 | 336.916 / 420.210 |
| B5.1 | 3 / 3 / 3 | 0 | 0 | 29014 | 74.258 / 92.830 |
| B5.2 | 3 / 3 / 3 | 0 | 0 | 74938 | 163.304 / 171.442 |
| B5.3 | 3 / 3 / 3 | 0 | 0 | 39768 | 95.007 / 127.716 |
| B5.4 | 2 / 3 / 3 | 1 | 0 | 52709 | 207.667 / 215.724 |
| B6.1 | 3 / 3 / 3 | 0 | 0 | 65955 | 174.910 / 210.393 |
| B6.2 | 1 / 3 / 3 | 2 | 0 | 114085 | 356.483 / 414.032 |
| B6.3 | 2 / 3 / 3 | 1 | 0 | 133603 | 319.599 / 504.662 |
| B6.4 | 3 / 3 / 3 | 0 | 0 | 112224 | 261.987 / 320.847 |
| B7.1 | 3 / 3 / 3 | 0 | 0 | 30573 | 114.971 / 117.525 |
| B7.2 | 3 / 3 / 3 | 0 | 0 | 158060 | 263.464 / 501.421 |
| B7.3 | 3 / 3 / 3 | 0 | 0 | 58586 | 129.443 / 184.987 |
| B7.4 | 3 / 3 / 3 | 0 | 0 | 62638 | 191.710 / 217.575 |
| B8.1 | 3 / 3 / 3 | 0 | 0 | 91217 | 257.500 / 269.040 |
| B8.2 | 2 / 3 / 3 | 1 | 0 | 178824 | 342.845 / 362.875 |
| B8.3 | 3 / 3 / 3 | 0 | 0 | 113939 | 225.865 / 353.879 |
| B8.4 | 3 / 3 / 3 | 0 | 0 | 40969 | 110.227 / 152.744 |
| B9.1 | 3 / 3 / 3 | 0 | 0 | 42934 | 107.382 / 118.713 |
| B9.2 | 3 / 3 / 3 | 0 | 0 | 72785 | 147.755 / 163.196 |
| B9.3 | 3 / 3 / 3 | 0 | 0 | 39500 | 87.891 / 111.187 |
| C1 | 3 / 3 / 3 | 0 | 0 | 83039 | 113.982 / 232.205 |
| C2 | 2 / 3 / 3 | 1 | 0 | 68493 | 111.247 / 249.984 |
| C3 | 3 / 3 / 3 | 0 | 0 | 268934 | 405.294 / 406.095 |
| C4 | 3 / 3 / 3 | 0 | 0 | 94783 | 106.741 / 236.872 |

### Failed attempts

| Task | Repeat | Error kind | Reason |
|---|---:|---|---|
| B2.2 | 1 | timeout | {"kind": "timeout", "message": "Command exceeded its deadline", "retryable": false} |
| B3.2 | 3 | transport | Collector SIGTERM interrupted collection; actual server cancellation recovered, no attempt retried |
| B3.3 | 1 | transport | Collector SIGTERM interrupted collection; actual server cancellation recovered, no attempt retried |
| B3.3 | 2 | transport | Collector SIGTERM interrupted collection; actual server cancellation recovered, no attempt retried |
| B4.2 | 1 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B4.2 | 3 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B4.3 | 1 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |
| B4.1 | 3 | timeout | Timed out waiting for run; reconnect using the last event ID |
| B4.2 | 2 | timeout | Timed out waiting for run; reconnect using the last event ID |
| B6.2 | 2 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B6.2 | 3 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B6.3 | 3 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B8.2 | 3 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| B5.4 | 2 | model | {"kind": "model", "message": "Provider request timed out", "retryable": true, "details": {"category": "timeout", "usage": {}, "usage_complete": false}} |
| C2 | 1 | model | {"kind": "model", "message": "Provider connection failed", "retryable": true, "details": {"category": "transport", "usage": {}, "usage_complete": false}} |

p95 uses nearest rank. Repeat-rate spread uses complete repeats only; its sample count is shown. Timing summaries include failed attempts when timings were recorded. Raw JSON and the JSON summary retain missing timings and unknown token usage.

## Frozen comparison

Campaign: `cp3-20261201-frozen`. Full CP3 live coverage: **True**.

Hashes bind records to declared source/settings; they do not attest a remote deployment.

## Basis and composite tasks

| Pair | Composite | Basis chain | Weakest basis rate | Composite pass/observed/expected | Interpretation |
|---|---|---|---|---|---|
| custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C1 | B2 → B1 → B7 → B4 → B5 | 50.0% | 2/3/3 | basis_not_perfect |
| custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C2 | B2 → B8 → B7 → B3 | 50.0% | 3/3/3 | basis_not_perfect |
| custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C3 | B1 → B6 → B5 → B4 | 91.7% | 1/3/3 | basis_not_perfect |
| custom-baseline+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C4 | B2 → B8 → B7 → B9 → B3 | 50.0% | 3/3/3 | basis_not_perfect |
| custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C1 | B2 → B1 → B7 → B4 → B5 | 91.7% | 3/3/3 | basis_not_perfect |
| custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C2 | B2 → B8 → B7 → B3 | 100.0% | 3/3/3 | compatible_on_tested_tasks |
| custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C3 | B1 → B6 → B5 → B4 | 91.7% | 3/3/3 | basis_not_perfect |
| custom-plan-execute+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C4 | B2 → B8 → B7 → B9 → B3 | 100.0% | 3/3/3 | compatible_on_tested_tasks |
| custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C1 | B2 → B1 → B7 → B4 → B5 | 58.3% | 3/3/3 | basis_not_perfect |
| custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C2 | B2 → B8 → B7 → B3 | 75.0% | 2/3/3 | basis_not_perfect |
| custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C3 | B1 → B6 → B5 → B4 | 58.3% | 3/3/3 | basis_not_perfect |
| custom-verify-final+deepseek-ai/DeepSeek-V4.1-Flash-1017 | C4 | B2 → B8 → B7 → B9 → B3 | 75.0% | 3/3/3 | basis_not_perfect |

Descriptive comparison on fixed tasks, not proof or causal identification. No independent-probability assumption. Missing data is inconclusive. Counterexample causes require reading execution traces.

Three repeats describe observed variation, not statistical significance. For three observations nearest-rank p95 is the maximum. Repeat numbers across different tasks do not identify a shared execution chain.
