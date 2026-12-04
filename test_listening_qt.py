import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QAudioDecoder,QMediaPlayer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication=None

from cet_listening import AttemptStore,DEMO,load_deck,show_listening

@unittest.skipUnless(QApplication,"PySide6 not installed; run again in Qt environment")
class QtListeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def wait_until(self,fn,seconds=4):
        until=time.monotonic()+seconds
        while not fn() and time.monotonic()<until:
            QTest.qWait(20)
        return fn()

    def test_audio_decodes_offline(self):
        dec=QAudioDecoder()
        dec.setSource(QUrl.fromLocalFile(str(load_deck(DEMO).audio)))
        got=[]
        dec.bufferReady.connect(lambda:got.append(dec.read().sampleCount()))
        dec.start()
        self.assertTrue(self.wait_until(lambda:bool(got) or bool(dec.errorString())))
        self.assertGreater(sum(got),0,dec.errorString())
        dec.stop()

    def test_hidden_until_submit_and_persists(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'lis.sqlite3'
            box=show_listening(None,path); box.show()
            self.assertFalse(hasattr(box,'transcript'))
            box.submit_button.click()
            self.assertIn('还有未答题目',box.status.text())
            deck=box.model.deck
            for i,(g,q) in enumerate(zip(box.groups,deck.questions)):
                g.button(q.correct if i!=1 else (q.correct+1)%len(q.choices)).click()
            box.submit_button.click()
            self.assertIn('2/3',box.summary.text())
            self.assertIn(deck.transcript,box.transcript.text())
            self.assertFalse(box.submit_button.isEnabled())
            box.close()
            with AttemptStore(path) as db:self.assertEqual(db.history(deck.key)[0][-1],[1])
            box2=show_listening(None,path)
            self.assertTrue(any('错题 2' in box2.questions_layout.itemAt(i).widget().text()
                                for i in range(box2.questions_layout.count())
                                if getattr(box2.questions_layout.itemAt(i).widget(),'text',None)))
            self.assertFalse(hasattr(box2,'transcript'))
            box2.close()

    def test_reopen_restores_draft_without_autoplay_and_reset_clears_it(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'lis.sqlite3';deck=load_deck(DEMO)
            box=show_listening(None,path);box.show()
            self.assertTrue(self.wait_until(lambda:box.seek.maximum()>0))
            box.groups[0].button(deck.questions[0].correct).click()
            pos=min(9000,box.seek.maximum())
            box.player.setPosition(pos);box.save_draft()
            box.close()
            with AttemptStore(path) as db:
                self.assertEqual(db.load_draft(deck.key)[0],{'0':deck.questions[0].correct})
            box2=show_listening(None,path);box2.show()
            self.assertEqual(box2.groups[0].checkedId(),deck.questions[0].correct)
            self.assertTrue(all(g.checkedId()<0 for g in box2.groups[1:]))
            self.assertTrue(self.wait_until(lambda:box2.player.position()==pos))
            self.assertFalse(box2.player.isPlaying())
            self.assertIn('已恢复',box2.status.text());self.assertIn('未自动播放',box2.status.text())
            self.assertTrue(box2.reset_button.isEnabled())
            box2.reset_button.click()
            self.assertTrue(all(g.checkedId()<0 for g in box2.groups))
            self.assertEqual(box2.player.position(),0)
            self.assertFalse(box2.reset_button.isEnabled())
            with AttemptStore(path) as db:self.assertIsNone(db.load_draft(deck.key))
            box2.close()
            box3=show_listening(None,path)
            self.assertTrue(all(g.checkedId()<0 for g in box3.groups))
            self.assertFalse(box3.reset_button.isEnabled())
            box3.close()

    def test_failed_submit_keeps_draft_and_success_cannot_resurrect_it(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'lis.sqlite3';deck=load_deck(DEMO)
            box=show_listening(None,path);box.show()
            box.groups[0].button(deck.questions[0].correct).click()
            box.submit_button.click()
            self.assertIn('还有未答题目',box.status.text())
            with AttemptStore(path) as db:self.assertIsNotNone(db.load_draft(deck.key))
            for i,(g,q) in enumerate(zip(box.groups,deck.questions)):
                if i:g.button(q.correct).click()
            with patch('cet_listening.AttemptStore.save',side_effect=sqlite3.Error('no storage')):
                box.submit_button.click()
            self.assertIn('暂未保存',box.status.text())
            with AttemptStore(path) as db:
                self.assertIsNotNone(db.load_draft(deck.key))
                self.assertEqual(db.history(deck.key),[])
            box.close()
            box2=show_listening(None,path)
            self.assertEqual(box2.groups[0].checkedId(),deck.questions[0].correct)
            for g,q in zip(box2.groups,deck.questions):g.button(q.correct).click()
            box2.submit_button.click()
            self.assertTrue(hasattr(box2,'summary'))
            with AttemptStore(path) as db:
                self.assertIsNone(db.load_draft(deck.key))
                self.assertEqual(len(db.history(deck.key)),1)
            self.assertFalse(box2.reset_button.isEnabled())
            box2.seek_audio(5000);box2.save_draft();box2.close()
            with AttemptStore(path) as db:self.assertIsNone(db.load_draft(deck.key))
            box3=show_listening(None,path)
            self.assertTrue(all(g.checkedId()<0 for g in box3.groups))
            self.assertFalse(box3.reset_button.isEnabled())
            past=[box3.questions_layout.itemAt(i).widget().text() for i in range(box3.questions_layout.count())
                  if hasattr(box3.questions_layout.itemAt(i).widget(),'text')]
            self.assertTrue(any('上次练习' in t for t in past))
            box3.close()

    def test_corrupt_audio_is_shown_not_silently_graded(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); (root/'bad.ogg').write_bytes(b'not an Ogg stream')
            obj=json.loads(DEMO.read_text());obj["audio"]="bad.ogg"
            p=root/'deck.json';p.write_text(json.dumps(obj))
            box=show_listening(None,root/'lis.sqlite3')
            self.assertTrue(box.set_deck(p))
            self.assertTrue(self.wait_until(lambda:box.audio_error))
            self.assertIn('无法解码',box.status.text())
            self.assertFalse(box.submit_button.isEnabled())
            self.assertEqual(box.player.mediaStatus(),QMediaPlayer.MediaStatus.InvalidMedia)
            box.close()

if __name__=='__main__':
    unittest.main()
