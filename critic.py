"""A structured review of the parts comparison sheet by the agent that looked at it.

Pixel tests miss what an eye sees (skin on a hair part, a wrong draw order, a seam across the neck).
The agent looking at the sheet records its review in a fixed form; this module checks the form and
decides the pass itself rather than trusting a "pass" flag, and keeps every serious miss in a log so
it can later become a pixel test. The form and the rule that the pass is recomputed in code follow
live2d-forge's critic (MIT). No model is called here.
"""
import json
import time

SEVERITIES = ('blocker', 'major', 'minor')
CATEGORIES = ('draw_order', 'missing_piece', 'seam', 'colour_shift', 'edge_halo', 'foreign_pixels', 'misplaced', 'face_degraded', 'other')
SCORES = ('fidelity', 'completeness', 'riggability')
INSTRUCTION = ('Look at the sheet: left is the approved picture, middle is the parts reassembled at rest, right is their difference '
               '(brighter is worse). Then look at each flagged part alone. Record: scores 1-10 for fidelity (does the reassembly '
               'match), completeness (is each part painted whole under what covers it) and riggability (can it move without tearing); '
               'and one issue per defect you can point to, with severity (blocker, major, minor), category (%s), the part name '
               'and one sentence saying where it is. Record what you see; do not record a pass.' % ', '.join(CATEGORIES))


def judge(review, minimum=7.5):
    """Validate a review and decide the pass from its contents. Returns the cleaned review with
    'passed' and 'reasons'. Raises ValueError on a malformed review."""
    if not isinstance(review, dict):
        raise ValueError('The review is an object with scores, issues and a summary')
    scores = review.get('scores')
    if not isinstance(scores, dict) or set(scores) != set(SCORES) or any(type(v) not in (int, float) or not 1 <= v <= 10 for v in scores.values()):
        raise ValueError('scores needs %s, each 1 to 10' % ', '.join(SCORES))
    issues = review.get('issues', [])
    if not isinstance(issues, list) or len(issues) > 60:
        raise ValueError('issues is a list of at most 60 entries')
    clean = []
    for issue in issues:
        if not isinstance(issue, dict) or issue.get('severity') not in SEVERITIES or issue.get('category') not in CATEGORIES:
            raise ValueError('Each issue needs a severity (%s) and a category (%s)' % (', '.join(SEVERITIES), ', '.join(CATEGORIES)))
        text = issue.get('description')
        if not isinstance(text, str) or not 8 <= len(text.strip()) <= 600:
            raise ValueError('Each issue needs a description of what is wrong and where (8 to 600 characters)')
        clean.append({'severity': issue['severity'], 'category': issue['category'], 'part': str(issue.get('part') or '')[:120], 'description': text.strip()})
    summary = review.get('summary')
    if not isinstance(summary, str) or len(summary.strip()) < 8:
        raise ValueError('summary: one or two sentences on what you saw')
    reasons = ['%s score %.1f is under %.1f' % (name, scores[name], minimum) for name in SCORES if scores[name] < minimum]
    serious = [i for i in clean if i['severity'] in ('blocker', 'major')]
    if serious:
        reasons.append('%d blocker or major issue(s)' % len(serious))
    return {'scores': {k: float(scores[k]) for k in SCORES}, 'issues': clean, 'summary': summary.strip()[:1200], 'passed': not reasons, 'reasons': reasons}


def log_misses(path, judged, context):
    """Append each blocker or major issue to a JSON-lines log. Returns how many were written."""
    rows = [i for i in judged['issues'] if i['severity'] in ('blocker', 'major')]
    if rows:
        with open(path, 'a', encoding='utf-8') as handle:
            for row in rows:
                handle.write(json.dumps({**row, **context, 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'turned_into_check': False}) + '\n')
    return len(rows)
