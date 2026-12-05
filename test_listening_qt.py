import json
import sqlite3
import tempfile
import time
import unittest
import wave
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

def make_wav_deck(root,stem,seconds,title):
    wav_path=root/f'{stem}.wav'
    with wave.open(str(wav_path),'wb') as wf:
        wf.setnchannels(1);wf.setsampwidth(2);wf.setframerate(8000)
        wf.writeframes(b'\x00\x00'*(8000*seconds))
    obj=json.loads(DEMO.read_text(encoding='utf-8'))
    obj['title']=title;obj['audio']=wav_path.name
    deck_path=root/f'{stem}.json'
    deck_path.write_text(json.dumps(obj),encoding='utf-8')
    return deck_path,load_deck(deck_path)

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

    def test_long_wav_resume_after_shorter_demo_and_same_url_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);db_path=root/'lis.sqlite3'
            long_path,long_deck=make_wav_deck(root,'long',60,'长录音续播')
            with AttemptStore(db_path) as db:
                db.save_draft(long_deck.key,{0:1},52000,100)
            box=show_listening(None,db_path);box.show()
            self.assertTrue(self.wait_until(lambda:box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia and box.seek.maximum()>0))
            self.assertLess(box.seek.maximum(),52000)
            self.assertTrue(box.set_deck(long_path))
            self.assertEqual(box.groups[0].checkedId(),1)
            with AttemptStore(db_path) as db:
                self.assertEqual(db.load_draft(long_deck.key),({'0':1},52000))
            self.assertTrue(self.wait_until(lambda:
                box.player.source()==QUrl.fromLocalFile(str(long_deck.audio))
                and box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia
                and box.player.isSeekable()
                and box.player.position()==52000
                and box.seek.value()==52000))
            self.assertGreaterEqual(box.seek.maximum(),59000)
            self.assertFalse(box.player.isPlaying())
            # Same-URL reopen should restore position cleanly without autoplay.
            self.assertTrue(box.set_deck(long_path))
            self.assertTrue(self.wait_until(lambda:
                box.player.source()==QUrl.fromLocalFile(str(long_deck.audio))
                and box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia
                and box.player.isSeekable()
                and box.player.position()==52000
                and box.seek.value()==52000))
            self.assertFalse(box.player.isPlaying())
            box.close()
            with AttemptStore(db_path) as db:
                self.assertEqual(db.load_draft(long_deck.key),({'0':1},52000))

    def test_rapid_switch_preserves_drafts_and_reset_submit_bad_audio(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);db_path=root/'lis.sqlite3'
            path_a,deck_a=make_wav_deck(root,'deck_a',60,'长音频 A')
            path_b,deck_b=make_wav_deck(root,'deck_b',70,'长音频 B')
            (root/'bad.ogg').write_bytes(b'not an Ogg stream')
            bad_obj=json.loads(DEMO.read_text(encoding='utf-8'))
            bad_obj['title']='坏音频';bad_obj['audio']='bad.ogg'
            bad_path=root/'bad.json';bad_path.write_text(json.dumps(bad_obj),encoding='utf-8')
            bad_deck=load_deck(bad_path)
            with AttemptStore(db_path) as db:
                db.save_draft(deck_a.key,{0:1},52000,100)
                db.save_draft(deck_b.key,{1:2},61000,100)
                db.save_draft(bad_deck.key,{0:0},12000,100)
            box=show_listening(None,db_path);box.show()
            self.assertTrue(self.wait_until(lambda:box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia and box.seek.maximum()>0))
            # Rapid A -> B switch before A finishes loading must not overwrite A's draft.
            self.assertTrue(box.set_deck(path_a))
            self.assertTrue(box.set_deck(path_b))
            self.assertTrue(self.wait_until(lambda:
                box.player.source()==QUrl.fromLocalFile(str(deck_b.audio))
                and box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia
                and box.player.isSeekable()
                and box.player.position()==61000
                and box.seek.value()==61000))
            self.assertEqual(box.groups[1].checkedId(),2)
            self.assertFalse(box.player.isPlaying())
            with AttemptStore(db_path) as db:
                self.assertEqual(db.load_draft(deck_a.key),({'0':1},52000))
                self.assertEqual(db.load_draft(deck_b.key),({'1':2},61000))
            # Clear draft on B resets position and DB draft.
            box.reset_button.click()
            self.assertEqual(box.player.position(),0)
            self.assertEqual(box.seek.value(),0)
            with AttemptStore(db_path) as db:self.assertIsNone(db.load_draft(deck_b.key))
            # Bad audio shows error, disables submit/play, and preserves its DB draft.
            self.assertTrue(box.set_deck(bad_path))
            self.assertTrue(self.wait_until(lambda:box.audio_error))
            self.assertFalse(box.play.isEnabled())
            self.assertFalse(box.submit_button.isEnabled())
            self.assertEqual(box.seek.value(),0)
            # Switching from bad audio to A recovers, restores 52000 ms, and submits cleanly.
            self.assertTrue(box.set_deck(path_a))
            with AttemptStore(db_path) as db:
                self.assertEqual(db.load_draft(bad_deck.key),({'0':0},12000))
            self.assertTrue(self.wait_until(lambda:
                box.player.source()==QUrl.fromLocalFile(str(deck_a.audio))
                and box.player.mediaStatus()==QMediaPlayer.MediaStatus.LoadedMedia
                and box.player.isSeekable()
                and box.player.position()==52000
                and box.seek.value()==52000))
            for g,q in zip(box.groups,deck_a.questions):g.button(q.correct).click()
            box.submit_button.click()
            self.assertTrue(hasattr(box,'summary'))
            with AttemptStore(db_path) as db:
                self.assertIsNone(db.load_draft(deck_a.key))
                self.assertEqual(len(db.history(deck_a.key)),1)
            box.close()

if __name__=='__main__':
    unittest.main()
