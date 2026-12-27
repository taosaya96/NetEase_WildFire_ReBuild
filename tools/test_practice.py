"""Small synthetic fixtures. The original client is never started."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.check_practice import compare


SERVER = """\
[semantics] ht=1 sid=2 key=Q status=ok
practice CELL useSkillRequestByClientMode idx=7 skill_id=2 ht=1
practice CELL useSkillRequestByClientMode idx=7 skill_id=2 ht=8
practice client-hit APPLY seq=1 sid=2 cue=0/1 target=3 dmg=8 dmg_src=client hp=20→12 on_server_damage=8 attacker=1 total=8
practice client-hit APPLY seq=2 sid=2 cue=0/1 target=3 dmg=0 dmg_src=client hp=13→13 on_server_damage=0 attacker=1 total=8
practice client-hit APPLY seq=3 sid=2 cue=0/1 target=3 dmg=1 dmg_src=client hp=13→12 on_server_damage=1 attacker=1 total=9
practice player_dmg 40→36/-4 mhp=40 reason=ai_client_hit
"""
CLIENT = """\
practice dmg accum damage=8 total=8
practice dmg accum damage=1 total=9
"""


class PracticeEvidenceTests(unittest.TestCase):
    def test_positive_only_and_regeneration(self):
        facts = compare(SERVER, CLIENT)
        self.assertEqual(facts["positive_damage_events"], 2)
        self.assertEqual(facts["zero_damage_events"], 1)
        self.assertEqual(facts["damage_total"], 9)
        self.assertEqual(facts["requests"], {"Q": 1, "E": 0, "R": 0, "ML": 0})
        self.assertEqual(facts["other_requests"], 1)
        self.assertEqual(facts["ai_hp_losses"], 1)

    def test_reject_inconsistent_server_evidence(self):
        for original, replacement in [
            ("seq=2", "seq=1"), ("hp=20→12", "hp=20→11"), ("total=9", "total=10"),
            ("target=3", "target=4"), ("attacker=1", "attacker=2"),
            ("on_server_damage=8", "on_server_damage=9"), ("40→36", "40→35"),
            ("dmg_src=client", "dmg_src=unknown"), ("skill_id=2", "skill_id=?"),
        ]:
            with self.subTest(field=original), self.assertRaises(ValueError):
                compare(SERVER.replace(original, replacement, 1), CLIENT)

    def test_reject_wrong_counter_even_when_final_total_matches(self):
        for client in (CLIENT.replace("damage=8", "damage=9"),
                       CLIENT.replace("total=8", "total=0"), CLIENT + CLIENT,
                       "\n".join(reversed(CLIENT.splitlines()))):
            with self.assertRaises(ValueError):
                compare(SERVER, client)

    def test_reject_missing_data(self):
        for server, client in (("", CLIENT), (SERVER, ""), (SERVER, "practice dmg accum ?")):
            with self.assertRaises(ValueError):
                compare(server, client)

    def test_reject_conflicting_labels(self):
        with self.assertRaises(ValueError):
            compare(SERVER + "[semantics] ht=1 sid=2 key=E status=ok", CLIENT)

    def test_exclude_old_client_output_only_on_exact_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder)
            before = run / "client.before.log"
            (run / "server.log").write_bytes(SERVER.encode())
            (run / "client.after.log").write_bytes((CLIENT + CLIENT).encode())
            before.write_bytes(CLIENT.encode())
            cmd = [sys.executable, "-B", str(Path(__file__).with_name("check_practice.py")),
                   str(run), "--client-before", str(before)]
            result = subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(json.loads(result.stdout)["damage_total"], 9)
            before.write_bytes(b"different")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
