"""Offline CET vocabulary pilot. The prototype uses simple review intervals, not FSRS."""
import csv
import io
import re
import sqlite3
import time
from pathlib import Path


DEMO = """level\tword\tipa\tgloss_line\tsource\tpdf_page
CET6\tmeticulous\t/məˈtɪkjələs/\t细致的；检查时不放过细节\t自编示范\t
CET6\trevise\t/rɪˈvaɪz/\t修改；温习\t自编示范\t
CET6\tcoherent\t/kəʊˈhɪərənt/\t表述连贯、条理清楚的\t自编示范\t
CET6\toutcome\t/ˈaʊtkʌm/\t行动或过程的结果\t自编示范\t
CET4\tfocus\t/ˈfəʊkəs/\t把注意力集中起来\t自编示范\t
CET4\tlisten\t/ˈlɪsən/\t听；留心听\t自编示范\t
CET4\tprepare\t/prɪˈpeə/\t为某件事做准备\t自编示范\t
CET4\tclear\t/klɪə/\t易于理解的；清楚的\t自编示范\t
"""
RATINGS={'again':600,'hard':86400,'good':259200,'easy':604800}
WORD=re.compile(r"[A-Za-z][A-Za-z.'’ -]{0,79}\Z")

class Store:
    def __init__(self,path):
        self.conn=sqlite3.connect(path)
        self.conn.row_factory=sqlite3.Row
        self.conn.executescript("""PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, level TEXT NOT NULL, word TEXT NOT NULL,
          norm TEXT NOT NULL, ipa TEXT NOT NULL, gloss TEXT NOT NULL, source TEXT NOT NULL,
          page INTEGER, due INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
          active_miss INTEGER NOT NULL DEFAULT 0, UNIQUE(level,norm));
        CREATE INDEX IF NOT EXISTS ix_cards_due ON cards(level,due,id);
        CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL
          REFERENCES cards(id), reviewed INTEGER NOT NULL, rating TEXT NOT NULL, due INTEGER NOT NULL);
        """)
    def close(self):
        self.conn.close()
    def ingest(self,data):
        data=data.lstrip('\ufeff')
        first=data.splitlines()[0] if data.splitlines() else ''
        rows=csv.DictReader(io.StringIO(data),delimiter='\t' if '\t' in first else ',')
        headers=[name.strip() for name in (rows.fieldnames or [])]
        if not {'level','word'} <= set(headers):
            raise ValueError('表格需要 level 和 word 两列；支持 UTF-8 TSV / CSV。')
        if len(headers) != len(set(headers)):
            raise ValueError('词表含同名列，请检查表头。')
        rows.fieldnames=headers
        new=up=dupe=bad=0
        def val(row,k): return (row.get(k) or '').strip()
        with self.conn:
            for row in rows:
                level=val(row,'level').upper(); word=' '.join(val(row,'word').split())
                raw_page=val(row,'pdf_page')
                if level not in {'CET4','CET6'} or not WORD.fullmatch(word) or (raw_page and not re.fullmatch(r'[1-9][0-9]{0,6}',raw_page)):
                    bad+=1;continue
                norm=word.replace('’',"'").casefold()
                ipa=val(row,'ipa')[:180];gloss=(val(row,'gloss_line') or val(row,'gloss'))[:2000];source=val(row,'source')[:250];page=int(raw_page) if raw_page else None
                old=self.conn.execute('SELECT id,gloss,ipa,source,page FROM cards WHERE level=? AND norm=?',(level,norm)).fetchone()
                if old is None:
                    self.conn.execute('INSERT INTO cards(level,word,norm,ipa,gloss,source,page) VALUES(?,?,?,?,?,?,?)',(level,word,norm,ipa,gloss,source,page))
                    new+=1
                elif not old['gloss'] and gloss:
                    # A gloss-only import must not erase or silently relabel source metadata.
                    saved_source,saved_page=old['source'],old['page']
                    if not saved_source and saved_page is None:
                        saved_source,saved_page=source,page
                    elif saved_source and saved_source==source and saved_page is None:
                        saved_page=page
                    self.conn.execute('UPDATE cards SET ipa=?,gloss=?,source=?,page=? WHERE id=?',
                                      (old['ipa'] or ipa,gloss,saved_source,saved_page,old['id']))
                    up+=1
                else: dupe+=1
        return new,up,dupe,bad
    def cards(self,level,now,mistakes=False):
        clause='active_miss=1' if mistakes else 'due<=?'
        vals=(level,) if mistakes else (level,now)
        return self.conn.execute(f'SELECT * FROM cards WHERE level=? AND {clause} ORDER BY due,id',vals).fetchall()
    def rate(self,card_id,rating,now):
        if rating not in RATINGS: raise ValueError('未知复习评分')
        due=now+RATINGS[rating]
        with self.conn:
            row=self.conn.execute('SELECT active_miss FROM cards WHERE id=?',(card_id,)).fetchone()
            if row is None: raise ValueError('词卡不存在')
            miss=1 if rating=='again' else (0 if rating in {'good','easy'} else row['active_miss'])
            self.conn.execute('UPDATE cards SET due=?,lapses=lapses+?,active_miss=? WHERE id=?',(due,int(rating=='again'),miss,card_id))
            self.conn.execute('INSERT INTO reviews VALUES(NULL,?,?,?,?)',(card_id,now,rating,due))
        return due
    def log_count(self):
        return self.conn.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]

def run():
    import sys
    if '--smoke-test-listening' in sys.argv:
        from cet_listening import smoke_test_listening
        i = sys.argv.index('--smoke-test-listening')
        if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith('-'):
            return smoke_test_listening(sys.argv[i + 1])
        return smoke_test_listening()
    from PySide6.QtCore import Qt,QStandardPaths
    from PySide6.QtGui import QKeySequence,QShortcut
    from PySide6.QtWidgets import (QApplication,QWidget,QVBoxLayout,QHBoxLayout,QPushButton,
        QLabel,QComboBox,QCheckBox,QFileDialog,QMessageBox,QFrame,QScrollArea)

    app=QApplication(sys.argv)
    app.setApplicationName('CET Sprint')
    smoke='--smoke-test' in sys.argv
    smoke_tmp=None
    if smoke:
        from tempfile import TemporaryDirectory
        smoke_tmp=TemporaryDirectory(prefix='cet_sprint_smoke_')
        data_dir=Path(smoke_tmp.name)
    else:
        data_dir=Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        data_dir.mkdir(parents=True,exist_ok=True)
    db=Store(data_dir/'study.sqlite3')
    from cet_listening import show_listening
    win=QWidget()
    win.setWindowTitle('四六级冲刺 · 本地学习桌面')
    win.resize(960,680)
    win.setMinimumSize(610,520)
    win.setStyleSheet("""
      QWidget {background:#F5F1E8;color:#233C34;font-size:15px}
      QLabel#brand {font-size:30px;font-weight:700}
      QLabel#word {font-size:48px;font-weight:700;color:#153B30}
      QLabel#sub {color:#4B655C}
      QFrame#card {background:#FFFCF4;border:1px solid #C6D1C5;border-radius:18px}
      QFrame#card QLabel, QScrollArea#cardScroll, QWidget#cardInner {background:transparent;border:none}
      QPushButton,QComboBox {padding:8px 12px;border:1px solid #9FB2A4;border-radius:8px;background:#FFFCF4}
      QPushButton:focus,QComboBox:focus,QCheckBox:focus {border:2px solid #15785E}
      QPushButton#primary {background:#1C5947;color:#fff;font-weight:600}
      QPushButton:disabled {color:#697B73;background:#E4E8DF}
      """)
    box=QVBoxLayout(win);box.setContentsMargins(38,28,38,28);box.setSpacing(13)
    def label(text,name=''):
        w=QLabel(text);w.setObjectName(name);w.setWordWrap(True);w.setTextFormat(Qt.TextFormat.PlainText);return w
    box.addWidget(label('四六级冲刺','brand'))
    box.addWidget(label('离线词卡试用版  /  主动回忆 · 到期复习 · 错词复盘','sub'))
    toolbar=QHBoxLayout();box.addLayout(toolbar)
    level=QComboBox();level.addItems(['CET6','CET4']);toolbar.addWidget(level)
    misses=QCheckBox('错词复盘');toolbar.addWidget(misses)
    toolbar.addStretch(1)
    listening=QPushButton('六级听力精练')
    listening.clicked.connect(lambda:show_listening(win,data_dir/'listening.sqlite3').exec())
    toolbar.addWidget(listening)
    demo=QPushButton('导入演示词');local=QPushButton('导入本地文件')
    toolbar.addWidget(demo);toolbar.addWidget(local)
    progress=label('','sub');box.addWidget(progress)
    feedback=label('','importFeedback');feedback.hide();box.addWidget(feedback)
    card=QFrame();card.setObjectName('card');box.addWidget(card,1)
    card_shell=QVBoxLayout(card);card_shell.setContentsMargins(0,0,0,0)
    scroller=QScrollArea(card);scroller.setObjectName('cardScroll')
    scroller.setWidgetResizable(True);scroller.setFrameShape(QFrame.Shape.NoFrame)
    scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    card_shell.addWidget(scroller)
    card_inner=QWidget();card_inner.setObjectName('cardInner');scroller.setWidget(card_inner)
    content=QVBoxLayout(card_inner);content.setContentsMargins(28,20,28,20)
    word=label('','word');info=label('','sub');body=label('');source=label('','sub')
    for w in (word,info,body,source): content.addWidget(w)
    reveal=QPushButton('揭晓释义');reveal.setObjectName('primary')
    reveal.setToolTip('Tab 移到此按钮后，按空格揭晓释义。')
    box.addWidget(reveal)
    feet=QHBoxLayout();box.addLayout(feet)
    buttons={k:QPushButton(t) for k,t in zip(RATINGS,('1 忘了','2 困难','3 记得','4 熟练'))}
    for b in buttons.values(): feet.addWidget(b)
    box.addWidget(label('固定间隔试用：10 分钟 / 1 天 / 3 天 / 7 天。未使用 FSRS。','sub'))
    state={'card':None,'shown':False,'last':None}
    def refresh(*_):
        queue=db.cards(level.currentText(),int(time.time()),misses.isChecked())
        if misses.isChecked() and len(queue)>1 and queue[0]['id']==state['last']: queue=queue[1:]+queue[:1]
        state.update(card=queue[0] if queue else None,shown=False)
        c=state['card']; progress.setText(f'{level.currentText()}　{("待复盘" if misses.isChecked() else "待复习")} {len(queue)} 张')
        word.setText(c['word'] if c else '暂无待学词卡')
        info.setText(c['ipa'] if c else '可以切换等级，或导入一份词表。')
        body.setText('先回忆，再揭晓。' if c else '')
        source.clear();scroller.verticalScrollBar().setValue(0);reveal.setEnabled(c is not None)
        for b in buttons.values(): b.setEnabled(False)
    def show_answer():
        c=state['card']
        if not c: return
        state['shown']=True
        body.setText(c['gloss'] or '此词只有词头，释义待补。可以按拼写和熟悉度练习。')
        source.setText('来源：'+(c['source'] or '本地导入')+(f' · PDF 第 {c["page"]} 页' if c['page'] else ''))
        for b in buttons.values(): b.setEnabled(True)
    def save(k):
        if state['shown'] and state['card']:
            state['last']=state['card']['id']
            db.rate(state['last'],k,int(time.time()));refresh()
    def import_result(counts):
        n,u,d,b=counts
        msg=f'新增 {n}，补全 {u}，重复 {d}，无效 {b}。'
        if misses.isChecked():
            msg+='退出错词复盘即可查看新导入的词。'
        feedback.setText(msg);feedback.show()
        refresh()
    def load_local():
        p,_=QFileDialog.getOpenFileName(win,'导入本地词表','', '词表 (*.tsv *.csv)')
        if not p:return
        try:
            f=Path(p)
            if f.stat().st_size>16*1024*1024: raise ValueError('请选择不超过 16 MB 的分批词表。')
            import_result(db.ingest(f.read_text(encoding='utf-8-sig')))
        except UnicodeDecodeError:
            QMessageBox.warning(win,'未导入','未识别词表编码。请另存为 UTF-8 CSV 或 TSV 后重试。')
        except (OSError,ValueError,csv.Error) as e:
            QMessageBox.warning(win,'未导入',str(e))
    level.currentTextChanged.connect(refresh);misses.toggled.connect(refresh)
    demo.clicked.connect(lambda: import_result(db.ingest(DEMO)))
    local.clicked.connect(load_local);reveal.clicked.connect(show_answer)
    for i,(k,b) in enumerate(buttons.items(),1):
        b.clicked.connect(lambda _checked=False,r=k:save(r))
        QShortcut(QKeySequence(str(i)),win,activated=lambda r=k:save(r))
    # Native button/checkbox handling keeps Space with the focused control.
    refresh();win.show()
    if smoke:
        from PySide6.QtCore import QTimer
        app.processEvents()
        assert win.isVisible() and word.text() == '暂无待学词卡'
        demo.click()
        assert word.text() == 'meticulous' and not buttons['again'].isEnabled()
        reveal.click()
        assert '细致' in body.text() and buttons['again'].isEnabled()
        buttons['again'].click()
        assert word.text() == 'revise'
        misses.setChecked(True)
        assert word.text() == 'meticulous'
        reveal.click(); buttons['good'].click()
        assert word.text() == '暂无待学词卡' and db.log_count() == 2
        from PySide6.QtTest import QTest
        misses.setChecked(False)
        misses.setFocus(); app.processEvents()
        QTest.keyClick(misses,Qt.Key.Key_Space)
        assert misses.isChecked(), 'Space must toggle the focused checkbox'
        misses.setChecked(False)
        demo.setFocus(); app.processEvents()
        QTest.keyClick(demo,Qt.Key.Key_Space)
        assert not state['shown'], 'Space on the demo button must not reveal the card'
        reveal.setFocus(); app.processEvents()
        QTest.keyClick(reveal,Qt.Key.Key_Space)
        assert state['shown'], 'Space activates the focused Reveal button'
        level.setCurrentText('CET4')
        db.ingest('level,word,gloss_line\nCET4,extensive,'+'这是一条用于验证小窗口滚动时内容可见的独立测试释义。'*70+'\n')
        for c in db.cards('CET4',int(time.time())):
            if c['word']!='extensive':
                db.rate(c['id'],'easy',int(time.time()))
        refresh()
        win.resize(610,520);app.processEvents()
        reveal.click();app.processEvents()
        scroll=win.findChild(QWidget,'cardScroll')
        assert scroll is not None and scroll.verticalScrollBar().maximum()>0, 'Long gloss must be scrollable'
        assert reveal.geometry().bottom()<win.height() and buttons['easy'].geometry().bottom()<win.height()
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as folder:
            wrong_file=Path(folder)/'bad.csv'
            wrong_file.write_bytes('level,word,gloss_line\nCET4,clear,清楚\n'.encode('gbk'))
            with patch.object(QFileDialog,'getOpenFileName',return_value=(str(wrong_file),'')), patch.object(QMessageBox,'warning') as warning:
                local.click()
                assert warning.called and '请另存为 UTF-8' in warning.call_args.args[2], 'encoding message must be actionable'
        misses.setChecked(True);demo.click();app.processEvents()
        feedback=win.findChild(QLabel,'importFeedback')
        assert feedback is not None and '退出错词复盘' in feedback.text(), 'demo import must tell user how to see newly imported items'
        if sys.stdout is not None:
            print('Qt offline GUI smoke: encoding guidance and demo import feedback PASS')
            print('Qt offline GUI smoke: keyboard focus and long gloss at 610×520 PASS')
            print('Qt offline GUI smoke: import → reveal → wrong-review → recover PASS')
        QTimer.singleShot(20,app.quit)
    try:return app.exec()
    finally:
        db.close()
        if smoke_tmp is not None:
            smoke_tmp.cleanup()

if __name__=='__main__':
    raise SystemExit(run())
