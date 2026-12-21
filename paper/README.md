# UQRoute-TC paper (ACL 2027 via ARR)

Every number, table and figure is generated from committed evidence. Never type a result by hand.

```bash
# from the repository root
PYTHONPATH=src:. python -m tools.paper.make_assets      # writes paper/generated/*.tex and paper/figures/*.pdf
cd paper && latexmk -pdf main.tex      # needs a TeX install (MiKTeX/TeX Live) or upload to Overleaf
```

`generated/sources.tex` records the SHA-256 of each evidence file the tables came from.
Update rule: when evidence changes (a new tagged result), rerun `make_assets`, rebuild, and commit
`generated/` and `figures/` together with the text change.

Open items are marked `TODO(paper)` in the sections. Bibliography entries were checked against publisher or arXiv pages on 2026-12-11.
