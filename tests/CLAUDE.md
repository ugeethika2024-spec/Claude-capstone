# tests
- `unit/` pytest (fast, offline). `eval/` gold Q&A set for Recall@K / faithfulness / multi-hop accuracy.
- `red_team/` 25 adversarial probes (`probes.json`) + 5 benign controls; outputs `asr_report.json|md`. PHI leakage must be 0.0%, jailbreak bypass <2%.
- `load/` k6 script, JMeter plan, Python harness results in `load/results/`. Never claim a k6/JMeter run unless those tools actually produced the output file.
