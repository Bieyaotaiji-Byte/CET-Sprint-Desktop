import json
import tempfile
import time
import unittest
from pathlib import Path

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
