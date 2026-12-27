"""Offline tests of X9 list/set recovery. No application imports."""
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

if __package__:
    from .literals import repair_lists
else:
    from literals import repair_lists


def fixture(values=(), scope="<module>", start=0, code=None, build=105):
    if code is None:
        code = b"".join(struct.pack("<BH", 130, start + i) for i in range(len(values)))
        code += struct.pack("<BH", build, len(values))
    return SimpleNamespace(co_consts=(None,) * start + tuple(values), co_code=code,
                           co_name=scope, co_flags=0)


class LiteralTests(unittest.TestCase):
    def repair(self, text, module):
        self.row = {"path": "client/helper/widget.py", "changes": []}
        return repair_lists(text, Mock(read_bytes=lambda: b"metadata"), self.row, lambda _: module)

    def test_separate_classes_same_pool_indexes(self):
        text = (b"class A:\n    __slots__ = merge_slots(x, [0,1,2,3,4])\n"
                b"class B:\n    __slots__ = [0,1,2,3,4]\n")
        mod = fixture([fixture("abcde", "A"), fixture("12345", "B")])
        result = self.repair(text, mod)
        self.assertIn(b"['a','b','c','d','e']", result)
        self.assertIn(b"['1','2','3','4','5']", result)
        self.assertEqual([e["scope"] for e in self.row["literal_lists"]], ["A", "B"])

    def test_high_operands_and_tuples(self):
        mod = fixture([b"\xff", "name", (1, 2), 9, 10], start=257)
        text = b"args = [257, 258,\n 259,260,261]\n"
        out = self.repair(text, mod)
        self.assertEqual(out, b"args = [b'\\xff', 'name',\n (1, 2),9,10]\n")
        self.assertEqual(out.count(b"\n"), text.count(b"\n"))

    def test_nonzero_set_in_method(self):
        # SRC: client/system/havokmanager.o AnimationManager.__init__.
        raw = bytes.fromhex("820c00 820d00 820e00 820f00 821000 740500")
        func = fixture("abcde", "__init__", start=12, code=raw)
        mod = fixture([fixture([func], "AnimationManager")])
        text = (b"class AnimationManager:\n    def __init__(self):\n"
                b"        names = {\n         12, 13, 14, 15, 16}\n")
        rendered = self.repair(text, mod)
        self.assertEqual(rendered, text.replace(b"12, 13, 14, 15, 16", b"'a', 'b', 'c', 'd', 'e'"))
        self.assertEqual(self.row["literal_sets"], [
            dict(scope="AnimationManager.__init__", line=3, first=12, count=5, offset=0)])
        self.assertNotIn("literal_lists", self.row)

    def test_cursor_repeated_pool_indexes_in_method(self):
        # SRC: guis/cursor.o::UICursor.init_path_map repeats 23, 24 and 27.
        operands = list(range(1, 24)) + [23, 24, 24, 25, 26, 27, 27] + list(range(28, 34))
        raw = b"".join(struct.pack("<BH", 130, i) for i in operands) + b"\x69\x24\x00"
        names = ["cursor_%s" % i for i in range(34)]
        func = fixture(names, "init_path_map", code=raw)
        mod = fixture([fixture([func], "UICursor")])
        prefix = b"class UICursor:\n    def init_path_map(self):\n        CURSOR_IMG = "
        rendered = self.repair(prefix + repr(operands).encode(), mod)
        self.assertEqual(rendered, prefix + repr([names[i] for i in operands]).encode())
        self.assertEqual(self.row["literal_lists"][0]["indexes"], operands)

    def test_nonconsecutive_indexes_use_exact_order_and_operand_kind(self):
        raw = bytes.fromhex("820300 820100 820000 820300 820100 690500")
        text = b"values = [3,1,0,3,1]"
        self.assertEqual(self.repair(text, fixture("abcd", code=raw)), b"values = ['d','b','a','d','b']")
        self.assertEqual(self.repair(text, fixture(range(4), code=raw)), text)
        for bad in [raw[:3] + b"\x62" + raw[4:], raw.replace(b"\x82\x03", b"\x82\x02")]:
            self.assertEqual(self.repair(text, fixture("abcd", code=bad)), text)
        self.assertEqual(self.repair(text, fixture("abc", code=raw)), text)
        self.assertEqual(self.repair(b"xs=[1,2,80000,4,1]", None), b"xs=[1,2,80000,4,1]")

    def test_reuse_complex_constants(self):
        raw = bytes.fromhex("820000 820100 820100 820000 820100 690500")
        self.assertEqual(self.repair(b"xs=[0,1,1,0,1]", fixture([10j, 10-10j], code=raw)),
                         b"xs=[10j,(10-10j),(10-10j),10j,(10-10j)]")

    def test_mixed_local_global_and_constants(self):
        # SRC: cdcontroller.o::initAll, direct operand types and ordering.
        raw = bytes.fromhex("820100 620300 620300 820100 820100 820100 6e0200 "
                            "6e0200 820100 6e0200 820200 820100 6e0200 690d00")
        mod = fixture([None, 0.0, 0], code=raw)
        mod.co_varnames = ("self", "cfg", "skillID", "cdTime2")
        mod.co_names = ("iteritems", "float", "False")
        text = b"xs=[1, cdTime2, cdTime2, 1, 1, 1, False, False, 1, False, 2, 1, False]"
        self.assertEqual(self.repair(text, mod),
                         b"xs=[0.0, cdTime2, cdTime2, 0.0, 0.0, 0.0, False, False, 0.0, False, 0, 0.0, False]")
        evidence = self.row["literal_lists"][0]
        self.assertEqual(evidence["loads"][1], (98, 3))
        self.assertEqual(evidence["operands"][1], "cdTime2")
        for replaced in (text.replace(b"cdTime2", b"cdTime"), text.replace(b"False", b"True")):
            self.assertEqual(self.repair(replaced, mod), replaced)
        mod.co_names = ()
        self.assertEqual(self.repair(text, mod), text)

    def test_ambiguous_scope_and_mismatched_counts_are_unchanged(self):
        body = b"def f():\n    return [0,1,2,3,4]\n"
        duplicate = fixture([fixture("abcde", "f"), fixture("12345", "f")])
        self.assertEqual(self.repair(body + body, duplicate), body + body)
        with_extra = b"xs = [0,1,2,3,4]\nys = [0,1,2,3,4]"
        self.assertEqual(self.repair(with_extra, fixture("abcde")), with_extra)

    def test_same_indexes_in_list_and_set(self):
        text = b"xs=[0,1,2,3,4]\nys={0,1,2,3,4,}\n"
        a = fixture("abcde")
        b = fixture("abcde", build=116)
        as_list = b"xs=['a','b','c','d','e']\n"
        as_set = b"ys={'a','b','c','d','e',}\n"
        self.assertEqual(self.repair(text, a), as_list + text.splitlines(keepends=True)[1])
        self.assertEqual(self.repair(text, b), text.splitlines(keepends=True)[0] + as_set)
        self.assertEqual(self.repair(text, fixture("abcde", code=a.co_code + b.co_code)), as_list + as_set)
        self.assertEqual(self.row["literal_lists"][0]["offset"], 0)
        self.assertEqual(self.row["literal_sets"][0]["offset"], len(a.co_code))

    def test_unchanged_numbers_unmatched_and_quoted_sets(self):
        text = b"xs={12,13,14,15,16} # {12,13,14,15,16}\ns='{12,13,14,15,16}'\n"
        self.assertEqual(self.repair(text, fixture(range(12, 17), start=12, build=116)), text)
        self.assertEqual(self.repair(text, fixture("abcde", start=12, build=116)),
                         text.replace(b"{12,13,14,15,16}", b"{'a','b','c','d','e'}", 1))
        for wrong in (fixture("abcde", start=13, build=116), fixture("abcde", start=12),
                      fixture("abcde", start=12, build=117)):
            self.assertEqual(self.repair(text, wrong), text)
        self.assertEqual(self.repair(b"xs={12,13,14,15,17}", fixture("abcde", start=12, build=116)),
                         b"xs={12,13,14,15,17}")

    def test_preserve_real_lists_comments_and_strings(self):
        text = b"xs=[0,1,2,3,4] # [0,1,2,3,4]\ns='[0,1,2,3,4]'\n"
        self.assertEqual(self.repair(text, fixture(range(5))), text)
        self.assertEqual(self.repair(text, fixture("abcde")),
                         text.replace(b"[0,1,2,3,4]", b"['a','b','c','d','e']", 1))
        short = b"xs = [0,1,2,3]"
        self.assertEqual(self.repair(short, fixture("abcd")), short)

    def test_require_instruction_boundary_count_and_scope(self):
        text = b"__all__ = [0,1,2,3,4]\n"
        op = fixture("abcde").co_code
        for raw in [b"\x82" + op, op[:-2] + b"\x04\0", op * 2, op[:7] + b"\x01" + op[8:]]:
            self.assertEqual(self.repair(text, fixture("abcde", code=raw)), text)
        self.assertEqual(self.repair(text, fixture([fixture("abcde", "nested")])), text)

    def test_excluded_modules_never_read_objects(self):
        for path in ("common/lib/crypto/cipher.py", "client/helper/resourcecheck.py"):
            text = b"items=[0,1,2,3,4]\nitems2={12,13,14,15,16}"
            self.assertEqual(repair_lists(text, None, {"path": path}, None), text)


if __name__ == "__main__":
    unittest.main()
