# Preregistration timeline

Every preregistration decision, the commit that fixed it, and that commit's committer date (UTC),
set by the author's machine except for merges made on GitHub. The anonymous mirror carries no git history, so this file lets reviewers check the
order: each `prereg-*` or `freeze-*` commit precedes the `results-*` commit holding the data it governs.
Full hashes resolve in the public repository after review. Same list as the paper's Appendix A table.

| Tag | Commit | Committed (UTC) | What it fixed |
|---|---|---|---|
| (no tag) | `f7ffc248c231ee3b77e3b74ae1bcd06c88e940fa` | 2026-11-30 20:43:22 | Earlier study: preregistration, Amendment 1 (panel split) |
| (no tag) | `feb557341a9b97d88699beb9a066cae28fc29048` | 2026-12-01 02:12:49 | Earlier study: development freeze; its held-out run |
| `prereg-amendment-2` | `9d77f30f4e35f752c2d9bf544a54075ff881a5b6` | 2026-12-07 02:30:56 | Model pairs, fallbacks, arms, primary test |
| `prereg-amendment-2-final` | `0897074a505fdd2aa428d057807025d9ef240dfa` | 2026-12-10 01:40:17 | Smoke eligibility and quota order |
| `prereg-amendment-3` | `8c9e71eadf109362debe8c3fe828406717ddcc15` | 2026-12-10 07:03:41 | Small models on A10 hardware (superseded) |
| `prereg-amendment-4` | `50470374cda2e65532e2e2a81308bf7040915359` | 2026-12-10 20:06:53 | All roles on one Modal A100-80GB |
| `prereg-amendment-5` | `e51804c06e8ff2d3192758992acdc9462f2b361b` | 2026-12-10 21:21:40 | Gemma same-role message merging |
| `prereg-amendment-5.1` | `7121807c23f2aab55a1d6647176192ac86c440f1` | 2026-12-10 21:35:16 | Gemma end-of-turn token alignment |
| `prereg-amendment-6` | `d88ee7a85eef76daa8c638d5eedf8d64e0118f31` | 2026-12-10 22:30:06 | Warm-up excluded from budget; line-ending-independent hashes |
| `prereg-n1` | `1a3e3827e81e88ee3b7f00ec94113280c62e86d4` | 2026-12-10 23:01:35 | Error-text ablation, before any N1 data |
| `freeze-cutoff-pair-a` | `ae0312517c3ed92f066219899f0a15c755906aac` | 2026-12-11 00:12:50 | Pair A cutoffs and fault setting |
| `freeze-cutoff-pair-b` | `a10daf67e7a18cd82a5869be7d5802fab7a83264` | 2026-12-11 02:11:29 | Pair B cutoff, persistent setting |
| `plan-cost-analysis` | `96b1b512da7685a242d668b9ff8a505efb11b1fa` | 2026-12-11 01:30:08 | Cost plan, before held-out outputs were read |
| `results-heldout-v1` | `1f9ddb9507ea11109876066b9256e8ea55cd1eff` | 2026-12-11 02:48:57 | Pair A and B held-out runs |
| `freeze-cutoff-n1` | `c9dc347a112ba5789d1d71ee987eb358fe00b1aa` | 2026-12-11 03:07:49 | N1 stripped cutoff |
| `results-n1-v1` | `18ffc63918a5b798e2d569f1575a0f2ad41ff7ac` | 2026-12-11 03:55:21 | N1 held-out run and analysis |
| `prereg-amendment-7` | `49b2f4c74f88e4307e77e7871a7a5a69551cf422` | 2026-12-11 16:28:44 | 72B fallback, predictions, before any request |
| `results-amendment-7` | `383beb38158b364cf13523c94510b48d9253e204` | 2026-12-11 17:18:47 | Pair C held-out run |
| `prereg-amendment-9` | `59be41ce0abb073c5ad5ed38b316a3591535887d` | 2026-12-12 06:03:19 | Changed-call fault, predictions, before any request |
| `results-amendment-9` | `a1e2ef8d5881e9408296d8c9cb63c7bb107222ce` | 2026-12-12 06:45:06 | Changed-call held-out run |
| `prereg-amendment-10` | `966d1792985491404d485f95e436e2fce3ff233d` | 2026-12-13 21:09:25 | Unstated-change fault, predictions, before any request |
| `results-amendment-10` | `970830a111c8aa83282d1d417d1216c57f415b4c` | 2026-12-13 21:49:27 | Unstated-change held-out run |
| `prereg-amendment-11` | `684180ba7265f363dda0936fabe9734e42768f4f` | 2026-12-13 22:23:40 | Re-planning fallback, predictions, before any request |
| `results-amendment-11` | `32e4252232d77d4790169361c955881af9fced7e` | 2026-12-14 03:11:40 | Re-planning fallback held-out run |

No Amendment 8 was registered; the number was skipped.
