"""All network responses and signing keys are local test fixtures."""
import json, tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from collector import updates as u
from tools.release import publish,signed

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.key=Ed25519PrivateKey.generate()
        self.box=[1072,103,1211,136]
        self.record=publish(self.root,self.key,'Example/ARM')
        self.src=u.channel(self.root)
        self.raw=lambda:(self.root/'arm-feed.json').read_bytes()
        self.changes=[]
        self.load=lambda:u.Store(self.root/'cache',self.src,self.changes.append)
        self.s=self.load()
    def test_bind(self):
        self.assertEqual(u.verify(self.raw(),self.src)['app'],u.VERSION)
        self.assertEqual(self.changes,[u.DEFAULT])
        with self.assertRaises(ValueError):publish(self.root,Ed25519PrivateKey.generate(),pt=2,box=self.box)
        with self.assertRaises(ValueError):u.validate_channel({**self.src,'repository':'https://elsewhere'})
    def test_hot_reload_and_persistent_rollback(self):
        self.s.receive(self.raw(),True)
        publish(self.root,self.key,pt=2,box=self.box)
        self.assertTrue(self.s.receive(self.raw(),True))
        self.assertEqual(self.changes[-1],tuple(self.box))
        self.assertTrue(self.s.rollback())
        s=self.load()
        self.assertEqual(self.changes[-1],u.DEFAULT)
        self.assertFalse(s.receive(self.raw(),True))
        self.assertTrue(s.apply())
        self.assertEqual(self.changes[-1],tuple(self.box))
    def test_off_and_unchanged(self):
        self.assertFalse(self.s.receive(self.raw(),False))
        self.assertIsNone(self.s.read('current'))
        with patch.object(u,'atomic',side_effect=AssertionError('unnecessary write')):
            self.assertFalse(self.s.receive(self.raw(),False))
        self.assertTrue(self.s.apply())
    def test_bad_data(self):
        bad=json.loads(self.raw())
        bad['sig']=u.encode(bytes(64))
        with self.assertRaises(InvalidSignature):self.s.receive(json.dumps(bad).encode(),True)
        for d in [dict(box=[1,2,3,4]),dict(pt=-1),dict(repository='Wrong/Repo'),dict(app='v1'),dict(script='x')]:
            with self.assertRaises(ValueError):signed(self.key,self.src,{**self.record,**d})
        self.assertFalse(self.s.path.exists())
    def test_stale(self):
        old=self.raw()
        publish(self.root,self.key,pt=2,box=self.box)
        self.s.receive(self.raw(),True)
        with self.assertRaises(ValueError):self.s.receive(old,True)
        with self.assertRaises(ValueError):publish(self.root,self.key,pt=2,box=self.box)
    def test_write_error_and_activation_error(self):
        self.s.receive(self.raw(),True)
        publish(self.root,self.key,pt=2,box=self.box)
        with patch.object(u.os,'replace',side_effect=PermissionError):
            with self.assertRaises(PermissionError):self.s.receive(self.raw(),True)
        self.assertEqual(self.s.box(),u.DEFAULT)
        def fail(box):
            if box!=u.DEFAULT:raise RuntimeError()
        self.s.activate=fail
        with self.assertRaises(RuntimeError):self.s.receive(self.raw(),True)
        self.assertEqual(self.load().box(),u.DEFAULT)
    def test_feed_interval_and_recovery(self):
        self.assertEqual([u.next_delay(i) for i in range(6)],[300,600,1200,2400,3600,3600])
        self.s.receive(self.raw(),True)
        self.s.path.write_bytes(b'bad')
        self.assertTrue(self.load().recovered)
    def test_network(self):
        from urllib.error import HTTPError
        with patch.object(u,'build_opener') as mock:
            get=mock.return_value.open
            get.side_effect=HTTPError('unused',304,'',{},None)
            self.assertEqual(u.fetch(self.src,'tag'),(None,'tag'))
            req=get.call_args.args[0]
            self.assertEqual(req.get_header('If-none-match'),'tag')
            self.assertEqual(req.full_url,'https://raw.githubusercontent.com/Example/ARM/refs/heads/main/arm-feed.json')
    def test_program_version(self):
        with patch.object(u,'VERSION','1.2.0'):
            publish(self.root,self.key,app='1.2.0',summary='test')
        self.s.receive(self.raw(),False)
        self.assertEqual(u.release_url(self.src,self.s.read()['app']),'https://github.com/Example/ARM/releases/tag/v1.2.0')
        self.assertTrue(u.version('1.10.0')>u.version('1.9.1'))

if __name__=='__main__':unittest.main()

