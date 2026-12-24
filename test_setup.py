import os
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import server as s

class Setup(TestCase):
    def test_first_run(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, HARVEST_PAT="dummy-test-only", HARVEST_ACCOUNT_ID="12"):
            base = Path(directory)
            profile = base / ".local/profile.json"
            with patch.multiple(s, PROFILE=profile, ROOT=None, USER=None, ACCOUNT=None, TZ=None, identity={}), patch.object(Path,"home",return_value=base), patch.object(s.h.Client,"request",side_effect=[
                dict(id=45,first_name="Test",last_name="Person",timezone="Pacific Time (US & Canada)"),
                dict(name="Example",full_domain="example.harvestapp.com")]):
                s.connect()
                self.assertEqual(s.identity["name"],"Test Person")
                self.assertEqual(s.identity["url"],"https://example.harvestapp.com")
                self.assertEqual(s.TZ,"America/Los_Angeles")
                self.assertEqual(s.ROOT,base/".ip-harvest-entry/12/45")
                for file in base.rglob("*.json"):
                    self.assertNotIn("dummy-test-only",file.read_text())
