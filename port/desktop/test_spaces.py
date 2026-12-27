"""Exercise the local space adapter without starting a game or loading a map."""
import math
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, mock_open, patch

if __package__:
    from .scripts import x9_spaces
else:
    from scripts import x9_spaces


class SpacesTest(unittest.TestCase):
    def setUp(self):
        path = Path("client")
        ini = b"[Launch]\nCheckNetwork=1\n[Game]\nCheckNetwork=0\nEnableLoadingOptimizing2=15\n"
        self.enterContext(patch.object(x9_spaces, "open", mock_open(read_data=ini), create=True))
        self.enterContext(patch.object(os.path, "isfile", side_effect=lambda p: Path(p) == path / "option.ini"))
        self.enterContext(patch.dict(os.environ, WF_X9_RES=str(path / "res"),
                                    WF_X9_MEMORY_MB="8192", WF_X9_AVAILABLE_MEMORY_MB="3072"))
        self.bw = SimpleNamespace(
            createLocalSpace=Mock(return_value=0x80000001), clearLocalSpace=Mock(return_value=None),
            addSpaceGeometryMapping=Mock(return_value=0), delSpaceGeometryMapping=Mock(return_value=None),
            cameraSpaceID=Mock(side_effect=lambda sid=0: sid),
            projection=lambda: SimpleNamespace(farPlane=300), spaceLoadStatus=Mock(return_value=0.42))
        self.create = self.bw.createLocalSpace
        numbers = {"bounds/minX": -1, "bounds/maxX": 0, "bounds/minY": 0, "bounds/maxY": 0,
                   "totalChunk": 2, "chunkSize": 50.0}
        section = SimpleNamespace(readInt=numbers.get, readFloat=numbers.get)
        self.res = SimpleNamespace(openSection=Mock(return_value=section),
                                   isFile=Mock(side_effect=lambda path: not path.endswith("ffff0000o.cdata")))
        self.enterContext(patch.dict(sys.modules, BigWorld=self.bw, ResMgr=self.res))
        self.addCleanup(x9_spaces.uninstall)

    def test_game_options_choose_supported_path(self):
        host = x9_spaces.install()
        self.assertEqual(host.options["enableloadingoptimizing2"], "15")
        self.assertEqual(self.bw.getGameOption("CheckNetwork", "1"), "0")
        self.assertEqual(self.bw.getGameOption("missing", "fallback"), "fallback")
        self.assertEqual(self.bw.getGameOption("EnableLoadingOptimizing99", ""), "0")
        self.assertEqual(self.bw.getPhysicsMemoryInfo(), (3072, 8192))
        self.assertTrue(self.bw.forceSpaceTick(True))
        self.assertFalse(self.bw.enablePersonalitySpaceInterface(False))
        for name, args in (("loadSpaceChunks", (42,)), ("setSpaceInUse", (42, False)),
                           ("forceSpaceTick", (False,)), ("enablePersonalitySpaceInterface", (True,))):
            with self.assertRaises(NotImplementedError):
                getattr(self.bw, name)(*args)
        self.create.assert_not_called()

    def test_read_cache_never_marks_loaded(self):
        progress = self.bw.spaceLoadStatus
        host = x9_spaces.install()
        info = host.inspect_space("practice", True)
        self.assertEqual((info["declared_chunks"], info["chunk_pairs"]), (2, 1))
        info["chunk_pairs"] = 999
        self.assertEqual(host.inspect_space("universes/eg/practice/")["chunk_pairs"], 1)
        self.res.openSection.assert_called_once_with("universes/eg/practice/space.settings")
        self.assertEqual(self.bw.getAllSpaceInfo(), [])
        self.assertIs(self.bw.spaceLoadStatus, progress)
        self.assertEqual(self.bw.spaceLoadStatus(300), 0.42)
        self.create.assert_not_called()
        self.res.openSection.return_value = None
        with self.assertRaises(IOError):
            host.inspect_space("missing")
        with self.assertRaises(ValueError):
            host.inspect_space("../foreign")

    def test_native_lifetime_and_failed_calls(self):
        create = self.bw.createLocalSpace
        clear = self.bw.clearLocalSpace
        add = self.bw.addSpaceGeometryMapping
        remove = self.bw.delSpaceGeometryMapping
        camera = self.bw.cameraSpaceID
        host = x9_spaces.install()
        self.assertIs(x9_spaces.install(), host)
        sid = self.bw.createSpace()
        self.assertEqual(sid, create.return_value)
        add.side_effect = ValueError("mapping rejected")
        with self.assertRaises(ValueError):
            self.bw.addSpaceGeometryMapping(sid, None, "bad")
        self.assertEqual(self.bw.getAllSpaceInfo(), [(sid, "")])
        add.side_effect = None
        path = "universes/eg/practice"
        self.assertEqual(self.bw.addSpaceGeometryMapping(sid, None, path), 0)
        self.bw.cameraSpaceID(sid)
        self.assertAlmostEqual(self.bw.spaceMaxLoadPath(), 350 * math.sqrt(2))
        camera.assert_called_once_with(sid)
        remove.side_effect = ValueError("invalid handle")
        with self.assertRaises(ValueError):
            self.bw.delSpaceGeometryMapping(sid, 4)
        self.assertEqual(self.bw.getAllSpaceInfo(), [(sid, path)])
        remove.side_effect = None
        self.bw.delSpaceGeometryMapping(sid, 0)
        self.assertEqual(self.bw.getAllSpaceInfo(), [(sid, "")])
        self.bw.clearSpace(sid)
        self.bw.releaseSpace(sid)
        self.bw.releaseSpaceEx(0)
        with self.assertRaises(ValueError):
            self.bw.clearLocalSpace(sid)
        clear.assert_called_once_with(sid)
        self.assertEqual(self.bw.getAllSpaceInfo(), [])
        x9_spaces.uninstall()
        self.assertIs(self.bw.createLocalSpace, create)
        self.assertIs(self.bw.clearLocalSpace, clear)
        self.assertFalse(hasattr(self.bw, "getAllSpaceInfo"))

    def test_missing_native_binding_leaves_engine_untouched(self):
        del self.bw.clearLocalSpace
        original = vars(self.bw).copy()
        with self.assertRaisesRegex(RuntimeError, "clearLocalSpace"):
            x9_spaces.install()
        self.assertEqual(vars(self.bw), original)


if __name__ == "__main__":
    unittest.main()
