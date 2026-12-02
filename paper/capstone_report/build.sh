#!/bin/sh
set -eu

report_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$report_dir"

pdf_engine=${PANDOC_PDF_ENGINE:-xelatex}

if ! command -v pandoc >/dev/null 2>&1; then
    printf '%s\n' 'Pandoc with citeproc is required to build this report.' >&2
    exit 1
fi
if ! command -v "$pdf_engine" >/dev/null 2>&1; then
    printf 'PDF engine %s is missing. Install it or set PANDOC_PDF_ENGINE.\n' "$pdf_engine" >&2
    exit 1
fi

pandoc report.md --from=markdown --citeproc --bibliography=../references.bib \
    --resource-path=. --pdf-engine="$pdf_engine" \
    -V mainfont='DejaVu Serif' -V geometry:margin=0.85in \
    --output=report.pdf
pandoc report.md --from=markdown --citeproc --bibliography=../references.bib \
    --resource-path=. --output=report.docx
