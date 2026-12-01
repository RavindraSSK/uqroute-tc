"""Frozen held-out BFCL evaluation; no threshold fitting."""
import argparse
import subprocess
from pathlib import Path
from . import run
from .simulator import load_panel, digest, canonical, TERMINAL, RECOVERABLE
from .experiment import ARMS, matched_random
from uqroute_tc.inference.pilot import _atomic_json

ROOT = run.ROOT
EVIDENCE_SHA = 'c28b423f713449260f55630926ec88782b7a4586e5d1a3c1ff561b43324282fb'
ARCHIVE = 'uqroute_bfcl_evaluation.zip'


def frozen(panel, path):
    if digest(path.read_bytes()) != EVIDENCE_SHA:
        raise ValueError('Frozen development evidence changed')
    evidence = run.read(path)
    if (evidence['decision'] != 'development_complete' or evidence['setting'] != 'transient'
            or evidence['evaluation_executed'] or any(x['trigger'] for x in evidence['saturation'].values())):
        raise ValueError('Development did not authorize transient evaluation')
    for profile in panel['models_and_requests']['profiles'].values():
        revision = evidence['model_revisions'][profile['model_id']]
        if (profile['model_revision'], profile['tokenizer_revision'], profile['dtype']) != (revision, revision, 'float16'):
            raise ValueError('Model profile differs from development')
    return evidence['cutoffs']


class Evaluation(run.Development):
    def __init__(self, panel, cases, ledger, generation):
        super().__init__(panel, cases, ledger, generation)
        ids = panel['split']['frozen_evaluation_case_ids']
        if len(ids) != 78 or [c.case_id for c in cases] != ids or set(ids) & set(panel['split']['frozen_development_case_ids']):
            raise ValueError('Evaluation partition mismatch')
        self.cutoffs = frozen(panel, ROOT / 'docs/evidence/bfcl_development_v1.json')

    def score(self, setting, initials, small, fallback):
        if setting != 'transient':
            raise ValueError('Frozen setting is transient')
        return self.score_frozen(setting, initials, small, fallback, self.cutoffs)

    def score_frozen(self, setting, initials, small, fallback, cutoffs):
        if setting != 'transient' or cutoffs != frozen(self.panel, ROOT / 'docs/evidence/bfcl_development_v1.json'):
            raise ValueError('Frozen setting or cutoffs changed')
        rows, cutoffs = super().score_frozen(setting, initials, small, fallback, cutoffs)
        # Authorization is one shared dispatch, reported separately for each arm.
        rows = [dict(row, arm=arm) for row in rows for arm in (ARMS if row['fault'] == TERMINAL else (row['arm'],))]
        return rows, cutoffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--archive-dir', type=Path)
    parser.add_argument('--mode', choices=('preflight','collect','replay'), default='preflight')
    args = parser.parse_args()
    panel, cases = load_panel(ROOT / 'config/bfcl_multiturn_panel_v1.json', args.wheel, run.PANEL_SHA, 'evaluation')
    cutoffs = frozen(panel, ROOT / 'docs/evidence/bfcl_development_v1.json')
    run.preflight(cases, "evaluation")
    if args.mode == 'preflight':
        return
    if args.out is None or args.archive_dir is None or args.archive_dir.resolve().is_relative_to(args.out.resolve()):
        parser.error('Separate output and archive directories required')
    collect = args.mode == 'collect'
    if collect:
        run.check_runtime()
    elif not (args.out / 'manifest.json').is_file():
        parser.error('Replay requires saved checkpoint')
    revision = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip()
    binding = dict(split='evaluation', project_revision=revision, panel_sha256=run.PANEL_SHA,
                   bfcl_wheel_sha256=digest(args.wheel.read_bytes()), evidence_sha256=EVIDENCE_SHA,
                   case_ids=[c.case_id for c in cases], setting='transient', cutoffs=cutoffs)
    export = lambda directory: run.archive(directory, args.archive_dir, ARCHIVE)
    ledger = run.Ledger(args.out, export, binding)
    dev = Evaluation(panel, cases, ledger, run.read(ROOT / 'docs/config/task1_single_sample_v1.json')['single_sample'])
    try:
        if collect:
            with dev.model('small','transient-small') as request:
                initials = dev.initials(request)
                small = dev.candidates('transient', initials, 'small', request)
            with dev.model('fallback','transient-fallback') as request:
                fallback = dev.candidates('transient', initials, 'fallback', request)
        else:
            initials = dev.initials()
            small = dev.candidates('transient', initials, 'small')
            fallback = dev.candidates('transient', initials, 'fallback')
        rows, cutoffs = dev.score('transient', initials, small, fallback)
        if collect:
            with dev.model('small','transient-continuation') as request:
                dev.secondary('transient', initials, rows, request)
        else:
            dev.secondary('transient', initials, rows)
        matched_random(rows)
        summary = run.summarize(rows, cutoffs, panel['design']['bootstrap'])
        summary['authorization_control']['shared_dispatches'] = len(cases)
        summary['authorization_control']['by_arm'] = {arm: {'planned': sum(r['fault']==TERMINAL and r['arm']==arm for r in rows), 'exposed': sum(r['fault']==TERMINAL and r['arm']==arm and r['exposed'] for r in rows)} for arm in ARMS}
        summary.pop('saturation')  # evaluation cannot select a setting
        for name, value in [('transient-rows',rows),('transient-summary',summary),('decision',{'decision':'evaluation_complete','evaluation_executed':True,'setting':'transient'})]:
            path = args.out / (name+'.json')
            if collect:
                _atomic_json(path,value)
            elif canonical(run.read(path)) != canonical(value):
                raise ValueError(f'CPU replay diverged: {path}')
        print(f'{args.mode}: evaluation_complete')
    finally:
        if collect:
            export(args.out)

if __name__ == '__main__':
    main()
