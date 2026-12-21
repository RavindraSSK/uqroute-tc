# Responsible NLP Research checklist: answers to paste into the ARR form

Questions follow https://aclrollingreview.org/responsibleNLPresearch (checked 2026-12-11).
The checklist is filled in the OpenReview submission form, not appended to the PDF.
Section numbers refer to draft v2; re-check them after the last edit.

| ID | Answer | Section or justification |
| --- | --- | --- |
| A1 Limitations | Yes | Limitations (unnumbered section after §7). |
| A2 Risks | Yes | Ethics Statement, "Risks": a post-fault gate lets failing retries through silently (Appendix F); unsafe without a safeguard where wrong tool calls have consequences. |
| B Artifacts used or created | Yes | Benchmarks, models, released code and request logs. |
| B1 Cite creators | Yes | §2, §4 (BFCL, ToolMisuseBench, Qwen3, Qwen2.5, Llama 3.1, Gemma 3, AWQ, vLLM). |
| B2 Licenses | Yes | Appendix B. |
| B3 Intended use | Yes | Appendix B: both benchmarks are released for evaluating tool-using models; models used for research inference only; released artifacts are for research use. |
| B4 Personal data / offensive content | Yes | Appendix B: synthetic tool-use tasks with simulated environments; no personal information found. |
| B5 Documentation (domains, languages) | Yes | §4 and Appendix B: English, synthetic multi-turn tool-use tasks (file system, trading, travel and similar simulated APIs). |
| B6 Statistics and splits | Yes | §4 (98 BFCL cases: 20 development, 78 held-out in 77 groups; ToolMisuseBench 60 development, 120 held-out); exposed episodes per arm in Table 1. |
| C Computational experiments | Yes | |
| C1 Parameters, compute, infrastructure | Yes | §4: 8B, 32B (4-bit AWQ), 72B (4-bit AWQ, Amendment 7), 8B and 27B models; one NVIDIA A100-80GB on Modal for the new studies; Ethics Statement: about 2.9 A100-hours of measured request time in total (warm-up and smoke tests excluded); the earlier study ran on two NVIDIA T4 GPUs. |
| C2 Setup and hyperparameters | Yes | §3 (cutoff rule: top 25% of development NLL), §4 (decoding settings). No hyperparameter search: the only fitted value is the cutoff, frozen on development data before held-out runs. |
| C3 Descriptive statistics | Yes | §3 "Endpoints and statistics", §4: one near-greedy run per configuration with a fixed seed; 95% paired group-bootstrap intervals (2,000 draws, seed 42) for every comparison. |
| C4 Existing packages | Yes | §4: vLLM 0.30.0 (pinned image digest in the repository), bfcl-eval 2026.3.23, pinned model and tokenizer revisions. |
| D Human annotators or participants | No | No human annotation or human-subject research. D1–D5 not applicable. |
| E AI assistants | Yes | |
| E1 Information about AI use | Yes | Ethics Statement, "Use of AI assistants": Claude and ChatGPT/Codex used for code, analysis checks, literature search and text drafting; the author designed the study, made all preregistration decisions, reviewed all output and takes responsibility. |

Before submitting, confirm with any co-author that the E1 statement is accurate for them too.
