"""Match company names between lists (e.g. eligible stocks vs a Screener export) without
ever guessing: exact -> reviewed alias -> unique abbreviation. Ambiguity is reported, not resolved."""
from __future__ import annotations
import collections
from mapping import tokens


def _subseq(a, b):
    it = iter(b)
    return all(c in it for c in a)


SHORT_OK = {"co", "corp", "cos", "inds", "ind", "intl", "mfg", "engg"}


def abbrev_ok(short, full):
    """True if `short` (tokens) looks like a truncated or abbreviated form of `full` (tokens).
    Both names must have the same number of words, so 'Mahindra & Mahindra' never matches 'Mahindra & Mahindra
    Financial Services', and the first word must match exactly (or be a prefix of at least 5 letters), so 'ABB'
    never matches 'Abbott'."""
    if not short or len(short) != len(full) or sum(map(len, short)) < 5:
        return False
    for i, (s, f) in enumerate(zip(short, full)):
        if s == f:
            continue
        if i == 0:
            if len(s) >= 5 and f.startswith(s):
                continue
            return False
        if f.startswith(s) and (len(s) >= 3 or s in SHORT_OK):
            continue
        if len(s) >= 3 and s[0] == f[0] and _subseq(s, f):
            continue
        return False
    return True


def match_names(targets, pool, aliases=None):
    """targets: {key: [names]}; pool: {id: name}; aliases: {target name: pool name}.
    Returns {key: {"id", "method", "candidates"}} where id is None unless the match is certain."""
    aliases = aliases or {}
    index = collections.defaultdict(list)
    for pid, name in pool.items():
        index[tokens(name)].append(pid)
    out = {}
    for key, names in targets.items():
        names = [n for n in names if n]
        res = {"id": None, "method": "unmatched", "candidates": []}
        alias = next((aliases[n] for n in names if n in aliases), None)
        if alias is not None:
            ids = sorted(index.get(tokens(alias), []))
            res = {"id": ids[0] if len(ids) == 1 else None, "method": "reviewed_alias" if len(ids) == 1 else
                   ("ambiguous" if ids else "alias_not_found"), "candidates": ids}
        else:
            ids = sorted({i for n in names for i in index.get(tokens(n), [])})
            if len(ids) == 1:
                res = {"id": ids[0], "method": "exact_name", "candidates": ids}
            elif ids:
                res = {"id": None, "method": "ambiguous", "candidates": ids}
            else:
                cands = sorted({pid for pid, pn in pool.items() for n in names
                                if abbrev_ok(tokens(n), tokens(pn)) or abbrev_ok(tokens(pn), tokens(n))})
                if len(cands) == 1:
                    res = {"id": cands[0], "method": "abbreviation_unique", "candidates": cands}
                elif cands:
                    res = {"id": None, "method": "ambiguous", "candidates": cands}
        out[key] = res
    claims = collections.Counter(r["id"] for r in out.values() if r["id"] is not None)
    for r in out.values():
        if r["id"] is not None and claims[r["id"]] > 1:
            r.update(candidates=[r["id"]], id=None, method="conflict_same_target_for_several_stocks")
    return out
