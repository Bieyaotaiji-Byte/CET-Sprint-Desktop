import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cet_listening import DEMO, MAX_POSITION, AttemptStore, Round, load_deck

class ListeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()

    def deck_file(self, **changes):
        obj=json.loads(DEMO.read_text(encoding='utf-8'))
        obj.update(changes)
        p=self.root/'deck.json'
        p.write_text(json.dumps(obj),encoding='utf-8')
        return p

    def test_local_demo_is_not_a_real_paper(self):
        deck=load_deck(DEMO)
        self.assertEqual(deck.kind,'original')
        self.assertEqual(len(deck.questions),3)
        self.assertTrue(deck.audio.is_file())

    def test_no_reveal_before_complete_submission(self):
        deck=load_deck(DEMO)
        session=Round(deck)
        self.assertIsNone(session.report)
        with self.assertRaises(ValueError): session.submit()
        with self.assertRaises(ValueError): session.choose(0,9)
        for i,q in enumerate(deck.questions):
            session.choose(i,q.correct if i!=1 else (q.correct+1)%len(q.choices))
        report=session.submit()
        self.assertEqual((report.correct,report.total,report.wrong_questions),(2,3,(1,)))
        self.assertEqual(report.transcript,deck.transcript)
        with self.assertRaises(ValueError): session.choose(0,0)
        self.assertIs(session.submit(), report)

    def test_attempt_and_wrong_ids_persist_without_double_submit(self):
        deck=load_deck(DEMO)
        s=Round(deck)
        for i,q in enumerate(deck.questions): s.choose(i,(q.correct+1)%len(q.choices))
        report=s.submit()
        p=self.root/'attempt.sqlite3'
        with AttemptStore(p) as db:
            self.assertTrue(db.save(report,100))
            self.assertFalse(db.save(report,101))
        with AttemptStore(p) as db:
            self.assertEqual(db.history(deck.key)[0][1:],(100,0,3,[0,1,2]))

    def test_drafts_are_fingerprint_scoped_bounded_and_cleared_with_history(self):
        deck=load_deck(DEMO)
        other_root=self.root/'other';other_root.mkdir()
        other_obj=json.loads(DEMO.read_text(encoding='utf-8'));other_obj['title']='另一份练习'
        (other_root/'demo_listening.ogg').write_bytes(DEMO.with_name('demo_listening.ogg').read_bytes())
        (other_root/'deck.json').write_text(json.dumps(other_obj),encoding='utf-8')
        other=load_deck(other_root/'deck.json')
        p=self.root/'lis.sqlite3'
        with AttemptStore(p) as db:
            db.save_draft(deck.key,{0:2,-1:9,'x':3},-5,100)
            db.save_draft(other.key,{0:1},9000,100)
            db.save_draft(deck.key,{0:1},MAX_POSITION+99999,101)
        with AttemptStore(p) as db:
            self.assertEqual(db.load_draft(deck.key),({'0':1},MAX_POSITION))
            self.assertEqual(db.load_draft(other.key),({'0':1},9000))
        s=Round(deck)
        for i,q in enumerate(deck.questions): s.choose(i,q.correct)
        report=s.submit()
        with AttemptStore(p) as db:
            db.conn.execute("CREATE TRIGGER block_draft_delete BEFORE DELETE ON listening_drafts BEGIN SELECT RAISE(ABORT,'boom'); END")
            with self.assertRaises(sqlite3.Error): db.save(report,200)
            db.conn.execute('DROP TRIGGER block_draft_delete')
            self.assertEqual(db.history(deck.key),[])
            self.assertEqual(db.load_draft(deck.key),({'0':1},MAX_POSITION))
        with AttemptStore(p) as db:
            self.assertEqual(db.load_draft(deck.key),({'0':1},MAX_POSITION))
            self.assertTrue(db.save(report,200))
            self.assertIsNone(db.load_draft(deck.key))
            self.assertEqual(len(db.history(deck.key)),1)
            self.assertEqual(db.load_draft(other.key),({'0':1},9000))

    def test_audio_must_stay_next_to_the_deck(self):
        for x in ('../other.ogg','https://example.invalid/a.mp3','C:/x.wav','wrong.mp4'):
            with self.subTest(x=x), self.assertRaises(ValueError):
                load_deck(self.deck_file(audio=x))

    def test_missing_audio_and_invalid_key_are_refused(self):
        with self.assertRaisesRegex(ValueError,'音频'):
            load_deck(self.deck_file(audio='missing.ogg'))
        (self.root/'clip.wav').write_bytes(b'RIFFfake-data')
        with self.assertRaisesRegex(ValueError,'答案'):
            load_deck(self.deck_file(audio='clip.wav',questions=[{'prompt':'What?','choices':['A','B'],'correct':True,'explanation':'Check.'}]))

if __name__=='__main__':
    unittest.main()
