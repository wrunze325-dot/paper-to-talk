"""Two-call first draft from an actual case, presentation base and indexed material.

No model, online service, automatic interpretation of a brief or auto-approval.
"""
import argparse
import math
from pathlib import Path
import subprocess
import sys
import zipfile

from deck import Deck
from sources import index, load, save, sha

HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def prepare(a):
    case = load(a.case)
    require(case.get('case_id') not in ('', None), 'Read the original case_id before preparing')
    contract = case.get('output_contract')
    fields = (contract.get('required') or contract.get('required_fields') or contract.get('fields')
              if isinstance(contract, dict) else contract)
    print('Case:', case['case_id'], '| output_contract:', type(contract).__name__,
          '| declared fields (read full contract):', str(fields or 'inspect original')[:600])
    work = a.work
    require(not work.is_symlink() and not any(
        p.resolve().is_relative_to(work.resolve()) for p in [a.case, a.base, *a.sources]),
        'Keep work files outside inputs')
    work.mkdir(parents=True, exist_ok=True)
    require(not any(work.iterdir()), 'Use a fresh work directory')
    base = a.base.resolve(strict=True)
    inventory = Deck(base).inspect()
    save(work/'base.json', inventory)
    index(a.sources, work/'src')
    start = dict(case_id=case['case_id'], base=str(base), mode='edit' if a.edit else 'new')
    save(work/'start.json', dict(**start, slides=[]))
    save(work/'inputs.json', dict(**start, case=str(a.case.resolve()), case_sha=sha(a.case),
         base_sha=inventory['sha256'], inventory_sha=sha(work/'base.json'), index_sha=sha(work/'src/index.json')))
    print('Mode:', start['mode'], '| prior slides:', len(inventory['slides']), '| pt:', inventory['size_pt'])
    for k, layout in inventory['layouts'].items():
        slots = ' '.join(f"{s['type']}:{s['ph']}" for s in layout['shapes'] if s['ph'] is not None)
        print(k, layout['name'] or '-', slots)
    print('Read case/task, src/overview.md, originals and base.json. Edit start.json or write your own plan.')


def expand(plan, info, inventory):
    for key in ('case_id', 'mode', 'base'):
        value = plan.setdefault(key, info[key])
        same = Path(value).resolve() == Path(info[key]) if key == 'base' else value == info[key]
        require(same, key + ' differs from prepare; recheck the case, base and mode')
    plan['base'] = info['base']
    plan.setdefault('speaker', False)
    pages = plan['slides']
    require(isinstance(pages, list) and pages, 'Need a non-empty slides list in presentation order')
    require(str(plan.get('audience') or '').strip(), 'State the actual audience')
    for key in ('count', 'max_slides'):
        if key in plan:
            n = plan[key]
            require(type(n) is int and (len(pages) == n if key == 'count' else len(pages) <= n),
                    f'{key}={n}, got {len(pages)} slides; reconcile cover and appendix rules')
    if info['mode'] == 'edit':
        origins = [s['from'] for s in pages if 'from' in s]
        drop = plan.get('drop', [])
        require(origins and sorted(origins + drop) == list(range(1, len(inventory['slides'])+1)),
                'Account for each original slide once with from, or explicitly authorized drop')
    else:
        require(not any('from' in s for s in pages), 'Editing an existing slide requires prepare --edit')
    total = 0
    default_layout = plan.pop('layout', None)
    for n, s in enumerate(pages, 1):
        at = f'slide {n}: '
        sec = s.get('seconds')
        require(type(sec) in (int, float) and math.isfinite(sec) and sec > 0, at+'need positive seconds')
        total += sec
        require(isinstance(s.get('claim'), str) and s['claim'].strip(), at+'need one supported claim')
        refs = s.get('evidence')
        require(isinstance(refs, list) and refs, at+'need source evidence')
        for i, ref in enumerate(refs):
            if isinstance(ref, str):
                refs[i] = dict(at=ref, locator='L'+ref.split(':')[-1], supports=s['claim'])
        if 'from' in s:
            require('body' not in s, at+'edit by original shape ID; use replace/cells/blocks')
            continue
        require(isinstance(s.get('notes'), str) and s['notes'].strip(), at+'supply real speaking notes')
        layout = s.setdefault('layout', default_layout)
        native = inventory['layouts'].get(str(layout))
        require(type(layout) is int and native, at+'choose a numbered layout from base.json')
        s.setdefault('change', 'New slide on layout '+str(layout))
        if 'body' not in s:
            require(s.get('blocks'), at+'provide body or explicit blocks')
            continue
        require(not s.get('blocks'), at+'use body or blocks, not both')

        def slot(*kinds):
            hits = [r['ph'] for r in native['shapes'] if r['type'] in kinds and r['ph'] is not None]
            require(len(hits) == 1, at+'ambiguous or missing '+str(kinds)+'; specify blocks instead')
            return hits[0]

        body = s.pop('body')
        require(isinstance(body, str) and body.strip() or
                isinstance(body, list) and body and all(isinstance(v, str) and v.strip() for v in body),
                at+'body expects text or short lines; use blocks for figures / native tables')
        s['blocks'] = [dict(ph=slot('title', 'ctrTitle'), text=s['claim']),
                       dict(ph=slot('body', 'obj', 'subTitle'), text='\n'.join(body) if isinstance(body, list) else body,
                            bullet=isinstance(body, list))]
    if 'budget_seconds' in plan:
        budget = plan['budget_seconds']
        require(type(budget) in (int,float) and math.isfinite(budget) and total <= budget,
                f'Planned {total}s vs budget {budget}s; revise story and rehearse')
    if 'exact_seconds' in plan:
        exact = plan['exact_seconds']
        require(type(exact) in (int,float) and math.isclose(total, exact, rel_tol=0, abs_tol=1e-6),
                f'Planned {total}s vs required {exact}s; adjust pacing')
    print('Planned:', len(pages), 'slides,', total, 'seconds', flush=True)


def run(a):
    if a.cmd == 'prepare':
        return prepare(a)
    work, out = a.work.resolve(), a.out.resolve()
    require(not work.is_relative_to(out) and not out.is_relative_to(work), 'Separate work and output directories')
    info = load(work/'inputs.json')
    for file, key in [(info['case'], 'case_sha'), (info['base'], 'base_sha'),
                      (work/'base.json', 'inventory_sha'), (work/'src/index.json', 'index_sha')]:
        require(sha(file) == info[key], f'Changed {file}; prepare in fresh work and recheck citations')
    expanded = work/'expanded.json'
    files = [info['case'], info['base'], *(v['file'] for v in load(work/'src/index.json').values())]
    require(not any(Path(p).resolve().is_relative_to(out) for p in files), 'Keep original files outside output')
    if a.cmd == 'check':
        require(sha(expanded) == load(out/'build.json')['plan_sha256'], 'Output is not from this expanded plan')
        return subprocess.call([sys.executable, '-B', HERE/'review.py', 'validate', info['case'], out], cwd=work)
    out.mkdir(parents=True, exist_ok=True)
    require(not a.out.is_symlink() and all(p.name == 'result.json' and not p.is_symlink() for p in out.iterdir()),
            'Use a fresh output directory or one containing only a same-case partial result')
    result = out/'result.json'
    if a.partial or result.exists():
        draft = load(a.partial or result)
        require(draft.get('case_id') == info['case_id'] and
                draft.get('status') in ('partial', 'incomplete', 'draft', '部分完成', '未完成'),
                'Supply a same-case partial, not an unconfirmed final result')
        if result.exists():
            require(load(result) == draft, 'Do not replace a prior result')
        else:
            save(result, draft)
            require(load(result) == draft, 'Partial result could not be verified')
    plan = load(a.plan)
    expand(plan, info, load(work/'base.json'))
    save(expanded, plan)
    subprocess.run([sys.executable, '-B', HERE/'deck.py', 'build', expanded, work/'src/index.json', out], check=True)
    from review import render
    rc = render(out/load(out/'build.json')['output'])
    print('Review actual files against sources and task. No automatic final result or approval.')
    return rc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('prepare')
    for arg in ('case', 'work', 'base'):
        p.add_argument(arg, type=Path)
    p.add_argument('sources', nargs='+', type=Path)
    p.add_argument('--edit', action='store_true', help='base is the actual starting presentation')
    p = sub.add_parser('build')
    for arg in ('work', 'plan', 'out'):
        p.add_argument(arg, type=Path)
    p.add_argument('--partial', type=Path, help='explicit partial result for the actual contract')
    p = sub.add_parser('check')
    p.add_argument('work', type=Path)
    p.add_argument('out', type=Path)
    try:
        return run(parser.parse_args())
    except (ValueError, KeyError, OSError, TypeError, AttributeError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        sys.exit(f'STOP {type(e).__name__}: {e}')


if __name__ == '__main__':
    sys.exit(main())
