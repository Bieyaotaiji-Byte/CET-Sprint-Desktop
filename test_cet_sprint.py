from pathlib import Path
import tempfile
import unittest
from cet_sprint import Store, DEMO

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.sqlite3'
        self.db=Store(self.path)
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()
    def test_import_quality_and_dedupe(self):
        sample='level\tword\tgloss_line\tsource\tpdf_page\nCET6\tAble\t能够\tSample\t2\nCET6\table\t\tDuplicate\t7\nCET4\table\t能\tSample\t1\nXYZ\tbogus\tunknown\tSample\t1\n'
        self.assertEqual(self.db.ingest(sample),(2,0,1,1))
        self.assertEqual(len(self.db.cards('CET4',100)),1)
        c=self.db.cards('CET6',100)[0]
        self.assertEqual((c['word'],c['source'],c['page']),('Able','Sample',2))
    def test_refresh_gloss_does_not_change_progress(self):
        self.db.ingest('level\tword\tgloss_line\nCET6\talpha\t\n')
        card=self.db.cards('CET6',100)[0]
        self.db.rate(card['id'],'again',100)
        self.assertEqual(self.db.ingest('level\tword\tgloss_line\nCET6\talpha\t新释义\n'),(0,1,0,0))
        self.assertEqual(self.db.cards('CET6',100,mistakes=True)[0]['gloss'],'新释义')
    def test_review_queue_and_persist(self):
        self.db.ingest(DEMO)
        c=self.db.cards('CET6',100)[0]
        self.db.rate(c['id'],'again',100)
        self.assertNotIn(c['id'],[x['id'] for x in self.db.cards('CET6',101)])
        self.assertIn(c['id'],[x['id'] for x in self.db.cards('CET6',101,mistakes=True)])
        self.db.close()
        self.db=Store(self.path)
        self.db.rate(c['id'],'good',701)
        self.assertNotIn(c['id'],[x['id'] for x in self.db.cards('CET6',701,mistakes=True)])
        self.assertEqual(self.db.log_count(),2)
    def test_header_spaces_are_accepted(self):
        self.assertEqual(self.db.ingest('level, word, gloss_line\nCET4,vivid,生动的\n'),(1,0,0,0))
        self.assertEqual(self.db.cards('CET4',0)[0]['gloss'],'生动的')

    def test_fill_gloss_keeps_prior_source_page_and_ipa(self):
        self.db.ingest('level\tword\tipa\tgloss_line\tsource\tpdf_page\nCET6\talpha\t/a/\t\tOriginal\t42\n')
        card=self.db.cards('CET6',0)[0]
        self.db.rate(card['id'],'again',100)
        self.assertEqual(self.db.ingest('level\tword\tgloss_line\nCET6\talpha\t第一\n'),(0,1,0,0))
        c=self.db.cards('CET6',101,mistakes=True)[0]
        self.assertEqual((c['source'],c['page'],c['ipa'],c['due']),('Original',42,'/a/',700))

    def test_wrong_header_and_invalid_rating(self):
        with self.assertRaises(ValueError):
            self.db.ingest('bad\tcolumn\n1\t2\n')
        with self.assertRaises(ValueError):
            self.db.rate(5,'invalid',0)

if __name__=='__main__':
    unittest.main()
