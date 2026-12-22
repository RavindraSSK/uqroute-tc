# UQRoute-TC paper (TMLR submission)

Every number, table and figure is generated from committed evidence. Never type a result by hand.

```bash
# from the repository root
PYTHONPATH=src:. python -m tools.paper.make_assets      # writes paper/generated/*.tex and paper/figures/*.pdf
cd paper && latexmk -pdf main.tex      # needs a TeX install (MiKTeX/TeX Live) or upload to Overleaf
```

`main.tex` builds the anonymous submission. For a preprint server use `\usepackage[preprint]{tmlr}` with the author block filled in; for the camera-ready version use `[accepted]`.
`tmlr.sty`, `tmlr.bst` and `fancyhdr.sty` are unmodified copies from https://github.com/JmlrOrg/tmlr-style-file.
The earlier ACL-format version is in the git history (commit 6aba51f).

Submission rules this version follows: official template, main body under 12 pages, appendix after the references, AI use stated in a first-page footnote, no acknowledgments or author contributions before acceptance.

`generated/sources.tex` records the SHA-256 of each evidence file the tables came from.
Update rule: when evidence changes (a new tagged result), rerun `make_assets`, rebuild, and commit
`generated/` and `figures/` together with the text change.
