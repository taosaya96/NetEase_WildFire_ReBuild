"""Read-only comparison of a single original-client practice run.

Run on a fresh capture directory or use --client-before for an appended log.
Only output aggregated facts. Do not publish raw logs, accounts or captures.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

# SRC: wfsrv/legacy/tools/mercury_fake/hub/combat/client_authority.py
# and combat/skills.py. Client counter in client/res/editor/client/EditorConf.py.
HIT = re.compile(
    r"practice client-hit APPLY seq=(\d+) sid=(\d+) .*?target=(\d+) dmg=(\d+) "
    r"dmg_src=client hp=(\d+)→(\d+) on_server_damage=(\d+) attacker=(\d+)\b.*? total=(\d+)\b"
)
DAMAGE = re.compile(r"practice dmg accum damage=(\d+) total=(\d+)\b")
ACTION = re.compile(r"practice CELL useSkillRequestByClientMode .*?skill_id=(\d+) ht=(\d+)\b")
KEY = re.compile(r"\[semantics\] ht=(\d+) sid=(\d+) key=(ML|Q|E|R) status=ok\b")
AI = re.compile(r"practice player_dmg (\d+)→(\d+)/-(\d+) mhp=\d+ reason=ai_client_hit\b")


def compare(server, client):
    """Check one uninterrupted combat segment with one attacker and one target."""
    hits = [tuple(map(int, row)) for row in HIT.findall(server)]
    shown = [tuple(map(int, row)) for row in DAMAGE.findall(client)]
    attacks = [tuple(map(int, row)) for row in AI.findall(server)]
    if len(hits) != server.count("practice client-hit APPLY"):
        raise ValueError("Unrecognized hit format")
    if len(shown) != client.count("practice dmg accum"):
        raise ValueError("Unrecognized client accumulator format")
    if not hits or not shown:
        raise ValueError("Missing positive hit or client accumulator evidence")
    if len({(row[2], row[7]) for row in hits}) != 1:
        raise ValueError("Provide one combat segment with the same attacker and target")
    if len(attacks) != len(re.findall(r"practice player_dmg .*?reason=ai_client_hit\b", server)):
        raise ValueError("Unrecognized AI damage format")
    total = 0
    expected = []
    # Compare each hit separately. HP can regenerate between two events.
    for number, (seq, _, _, amount, before, after, applied, _, stated) in enumerate(hits, 1):
        total += amount
        if seq != number or before - after != amount or applied != amount or stated != total:
            raise ValueError(f"Sequence, per-hit HP or total mismatch at event {number}")
        if amount:
            expected.append((amount, stated))
    if expected != shown:
        raise ValueError("Client positive damage increments or totals disagree")
    if any(before - after != amount or amount <= 0 for before, after, amount in attacks):
        raise ValueError("AI damage disagrees with player HP")
    labels = {}
    for hero, sid, key in KEY.findall(server):
        if labels.setdefault((hero, sid), key) != key:
            raise ValueError("Conflicting labels in the server trace")
    actions = ACTION.findall(server)
    if len(actions) != server.count("practice CELL useSkillRequestByClientMode "):
        raise ValueError("Unrecognized skill request format")
    counts = Counter(labels.get((hero, sid)) for sid, hero in actions)
    return {
        "scope": "log comparison only",
        "requests": {key: counts[key] for key in ("Q", "E", "R", "ML")},
        "other_requests": counts[None],
        "positive_damage_events": len(shown),
        "zero_damage_events": len(hits) - len(shown),
        "damage_total": total,
        "ai_hp_losses": len(attacks),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Local folder containing server.log and client.after.log")
    parser.add_argument("--client-before", type=Path, help="Prior file if the client appended to it")
    args = parser.parse_args()
    raw = (args.run / "client.after.log").read_bytes()
    if args.client_before:
        old = args.client_before.read_bytes()
        if not raw.startswith(old):
            parser.error("The supplied previous file is not a prefix of this capture")
        raw = raw[len(old):]
    try:
        result = compare((args.run / "server.log").read_text("utf-8-sig", errors="replace"),
                         raw.decode("utf-8-sig", errors="replace"))
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
