import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
import server as s

DAY = '2026-12-24'
PAIR = dict(project='Testing', task='Review', project_id=1, task_id=2)

class Fake:
    posts = []

    def __init__(self, account):
        self.account = account

    def assignments(self):
        return [PAIR]

    def entries(self, *args):
        return []

    def request(self, path, payload=None):
        if path == '/users/me':
            return dict(id=s.USER, timezone=s.TZ)
        if path == '/company':
            return dict(wants_timestamp_timers=True)
        if path == '/time_entries':
            self.posts.append(payload)
            return dict(id=4)
        if path == '/time_entries/4':
            return dict(self.posts[-1], user=dict(id=s.USER), project=dict(id=1,name="Testing"),
                        task=dict(id=2,name="Review"), is_running=False, hours=1)
        raise AssertionError(path)

class Test(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(s, ROOT=root, ACCOUNT="123", USER=42, Client=Fake, tickets={}))
        (root/'drafts').mkdir()
        s.h.write_json(root/'config.json', dict(account_id=s.ACCOUNT,timezone=s.TZ))
        Fake.posts.clear()
        self.row = dict(PAIR,start='09:00',end='10:00',notes='Test',evidence='Private')
        self.body = dict(date=DAY,revision=s.read_day(DAY)['revision'],entries=[self.row],unresolved=[])
        self.body['revision']=s.action('save',self.body)['revision']

    def test_confirm_once(self):
        self.body['confirm']=s.action('review',self.body)['token']
        self.assertFalse(Fake.posts)
        self.assertEqual(s.action('submit',self.body)['count'],1)
        self.assertNotIn('evidence',Fake.posts[0])
        self.assertRaises(s.h.Error,s.action,'submit',self.body)
        self.assertEqual(len(Fake.posts),1)

    def test_edit(self):
        self.body['confirm']=s.action('review',self.body)['token']
        self.row['notes']='Updated'
        s.action('save',self.body)
        self.assertRaises(s.h.Error,s.action,'save',self.body)
        self.assertRaises(s.h.Error,s.action,'submit',self.body)
        self.assertFalse(Fake.posts)

    def test_overlap(self):
        self.body['entries'].append(self.row)
        self.body['revision']=s.action('save',self.body)['revision']
        self.assertRaises(s.h.Error,s.action,'review',self.body)

    def test_partial(self):
        self.body['confirm']=s.action('review',self.body)['token']
        with patch.object(s.h,'verify',side_effect=s.h.Error('Mismatch')):
            self.assertRaises(s.h.Error,s.action,'submit',self.body)
        self.assertRaises(s.h.Error,s.action,'review',self.body)
        self.assertEqual(len(Fake.posts),1)

    def test_update_verified_batch(self):
        self.body['confirm']=s.action('review',self.body)['token']
        s.action('submit',self.body)
        original = (s.ROOT/'receipts'/f'{DAY}.json').read_bytes()
        old = Fake(0).request('/time_entries/4')
        old.update(id=4,is_locked=False, approval_status='submitted')
        active = s.read_day(DAY)
        change = dict(self.row, id=4, base=s.version(old), notes='Updated')
        request = dict(date=DAY,revision=active['revision'],entries=[change],unresolved=[])
        request['revision']=s.action('save',request)['revision']
        def simulate(client,key,payload):
            self.assertEqual(key,4)
            self.assertNotIn('evidence',payload)
            old.update(payload)
            return old
        previous = Fake.request
        def read(client,path,payload=None):
            if path=='/time_entries/4':
                return old
            return previous(client,path,payload)
        with patch.object(Fake,'entries',return_value=[old]), patch.object(Fake,'request',read), patch.object(s,'patch_entry',side_effect=simulate) as update:
            request['confirm']=s.action('review',request)['token']
            old['is_locked']=True
            self.assertRaises(s.h.Error,s.action,'submit',request)
            update.assert_not_called()
            old['is_locked']=False
            request['confirm']=s.action('review',request)['token']
            s.action('submit',request)
            update.assert_called_once()
            self.assertEqual(len(Fake.posts),1)
            self.assertEqual(s.read_day(DAY)['archive']['4']['notes'],'Updated')
            self.assertEqual(original,(s.ROOT/'receipts'/f'{DAY}.json').read_bytes())
            self.assertRaises(s.h.Error,s.action,'submit',request)
