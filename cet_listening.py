"""Local-only listening rounds with versioned, persistent review history."""
import hashlib
import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

DEMO = Path(__file__).with_name("demo_listening.json")
AUDIO_EXTS = {".ogg", ".wav", ".mp3", ".m4a", ".flac", ".opus"}
NAME = re.compile(r"[^/\\:\x00]+\Z")

@dataclass(frozen=True)
class Question:
    prompt: str
    choices: tuple[str, ...]
    correct: int
    explanation: str

@dataclass(frozen=True)
class Deck:
    key: str
    kind: str
    title: str
    audio: Path
    transcript: str
    questions: tuple[Question, ...]

@dataclass(frozen=True)
class Report:
    attempt_id: str
    deck_key: str
    correct: int
    total: int
    wrong_questions: tuple[int, ...]
    transcript: str

def string(v, label, limit=1800):
    if not isinstance(v,str) or not v.strip() or len(v)>limit:
        raise ValueError(f"{label}不能为空或过长。")
    return v.strip()

def load_deck(path):
    path=Path(path).resolve()
    try:
        with path.open("rb") as f:
            raw=f.read(1024*1024+1)
        if len(raw)>1024*1024:
            raise ValueError("练习包 JSON 不能超过 1 MB。")
        obj=json.loads(raw.decode("utf-8-sig"))
    except (OSError,UnicodeError,json.JSONDecodeError) as exc:
        raise ValueError("练习包无法读取；请选择 UTF-8 JSON。") from exc
    if not isinstance(obj,dict) or type(obj.get("schema")) is not int or obj.get("schema") != 1:
        raise ValueError("练习包格式不受支持。")
    kind=obj.get("kind")
    if kind not in ("original","imported"):
        raise ValueError("kind 需为 original 或 imported。")
    name=string(obj.get("audio"),"音频文件名",240)
    p=Path(name)
    if not NAME.fullmatch(name) or p.suffix.lower() not in AUDIO_EXTS:
        raise ValueError("音频必须是练习包同目录下的单个音频文件名。")
    audio=(path.parent/p).resolve()
    if audio.parent!=path.parent or not audio.is_file():
        raise ValueError("未找到可用音频。请把音频和 JSON 放在同一目录。")
    records=obj.get("questions")
    if not isinstance(records,list) or not 1<=len(records)<=50:
        raise ValueError("每份练习包需有 1–50 题。")
    questions=[]
    for q in records:
        if not isinstance(q,dict) or not isinstance(q.get("choices"),list) or not 2<=len(q["choices"])<=5:
            raise ValueError("题目选项格式不正确。")
        choices=tuple(string(x,"选项",700) for x in q["choices"])
        ans=q.get("correct")
        if type(ans) is not int or not 0<=ans<len(choices):
            raise ValueError("答案索引超出范围或类型不正确。")
        questions.append(Question(string(q.get("prompt"),"题干"),choices,ans,string(q.get("explanation"),"解析")))
    try:
        size=audio.stat().st_size
        if not 0<size<=128*1024*1024:
            raise ValueError("音频为空或大于 128 MB。")
        sig=hashlib.sha256(raw+b"\0")
        with audio.open("rb") as f:
            for chunk in iter(lambda:f.read(256*1024),b""):
                sig.update(chunk)
    except OSError as exc:
        raise ValueError("无法读取音频文件。") from exc
    return Deck(sig.hexdigest(),kind,string(obj.get("title"),"标题",160),audio,string(obj.get("transcript"),"原文",32000),tuple(questions))

class Round:
    def __init__(self,deck):
        self.deck=deck
        self.choices={}
        self.report=None
        self.attempt_id=uuid.uuid4().hex
    def choose(self,q,i):
        if self.report is not None:
            raise ValueError("已交卷，请打开新的练习。")
        if type(q) is not int or not 0<=q<len(self.deck.questions):
            raise ValueError("题目不存在。")
        if type(i) is not int or not 0<=i<len(self.deck.questions[q].choices):
            raise ValueError("选项不存在。")
        self.choices[q]=i
    def submit(self):
        if self.report is not None: return self.report
        n=len(self.deck.questions)
        if len(self.choices)!=n:
            raise ValueError("还有未答题目。")
        wrong=tuple(i for i,q in enumerate(self.deck.questions) if self.choices[i]!=q.correct)
        self.report=Report(self.attempt_id,self.deck.key,n-len(wrong),n,wrong,self.deck.transcript)
        return self.report

class AttemptStore:
    def __init__(self,path):
        self.conn=sqlite3.connect(path)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS listening_attempts (
            id TEXT PRIMARY KEY, deck TEXT NOT NULL, completed INTEGER NOT NULL,
            correct INTEGER NOT NULL, total INTEGER NOT NULL, wrong TEXT NOT NULL)""")
        self.conn.execute("CREATE INDEX IF NOT EXISTS attempt_deck ON listening_attempts(deck,completed)")
    def __enter__(self): return self
    def __exit__(self,*_): self.conn.close()
    def save(self,report,now):
        with self.conn:
            return self.conn.execute("INSERT OR IGNORE INTO listening_attempts VALUES(?,?,?,?,?,?)",
                (report.attempt_id,report.deck_key,now,report.correct,report.total,json.dumps(report.wrong_questions))).rowcount==1
    def history(self,deck_key):
        return [(*r[:4],json.loads(r[4])) for r in self.conn.execute(
            "SELECT id,completed,correct,total,wrong FROM listening_attempts WHERE deck=? ORDER BY completed DESC,rowid DESC LIMIT 30",(deck_key,))]

def show_listening(parent,db_path):
    from PySide6.QtCore import Qt,QUrl
    from PySide6.QtMultimedia import QAudioOutput,QMediaPlayer
    from PySide6.QtWidgets import (QButtonGroup,QComboBox,QDialog,QFileDialog,QFrame,
        QHBoxLayout,QLabel,QPushButton,QRadioButton,QScrollArea,QSlider,QVBoxLayout,QWidget)
    class Dialog(QDialog):
        def __init__(self):
            super().__init__(parent)
            self.setWindowTitle("六级听力精练 · 离线")
            self.setMinimumSize(590,485);self.resize(880,690)
            self.model=None;self.groups=[];self.audio_error=False
            self.player=QMediaPlayer(self);self.output=QAudioOutput(self)
            self.player.setAudioOutput(self.output);self.output.setVolume(.6)
            self.layout=QVBoxLayout(self)
            self.heading=self.label("六级听力精练")
            self.layout.addWidget(self.heading)
            self.subtitle=self.label("");self.layout.addWidget(self.subtitle)
            controls=QHBoxLayout();self.layout.addLayout(controls)
            self.play=QPushButton("播放");self.play.clicked.connect(self.toggle);controls.addWidget(self.play)
            self.seek=QSlider(Qt.Orientation.Horizontal);self.seek.setRange(0,0);self.seek.setAccessibleName("音频进度")
            self.seek.sliderMoved.connect(self.player.setPosition);controls.addWidget(self.seek,1)
            self.speed=QComboBox();self.speed.addItems(["0.75×","1.00×","1.25×"]);self.speed.setCurrentIndex(1)
            self.speed.setAccessibleName("播放速度");self.speed.currentIndexChanged.connect(lambda i:self.player.setPlaybackRate((.75,1,1.25)[i]))
            controls.addWidget(self.speed)
            self.player.durationChanged.connect(self.duration_changed)
            self.player.positionChanged.connect(self.position_changed)
            self.player.playbackStateChanged.connect(lambda *_:self.play.setText("暂停" if self.player.isPlaying() else "播放"))
            self.player.errorOccurred.connect(self.decode_error)
            self.status=self.label("");self.layout.addWidget(self.status)
            self.scroll=QScrollArea();self.scroll.setWidgetResizable(True)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.layout.addWidget(self.scroll,1)
            bottom=QHBoxLayout();self.layout.addLayout(bottom)
            self.open=QPushButton("打开本地练习包…");self.open.clicked.connect(self.choose_file);bottom.addWidget(self.open)
            self.demo=QPushButton("重开原创练习");self.demo.clicked.connect(lambda:self.set_deck(DEMO));bottom.addWidget(self.demo)
            bottom.addStretch(1)
            self.submit_button=QPushButton("交卷并看原文");self.submit_button.clicked.connect(self.submit);bottom.addWidget(self.submit_button)
            self.set_deck(DEMO)
        def label(self,text):
            w=QLabel(text);w.setTextFormat(Qt.TextFormat.PlainText);w.setWordWrap(True);return w
        def duration_changed(self,v): self.seek.setRange(0,min(v,2147483647))
        def position_changed(self,v):
            if not self.seek.isSliderDown(): self.seek.setValue(v)
        def decode_error(self,*_):
            self.audio_error=True
            self.status.setText("音频无法解码。请检查文件后重新打开练习包。")
            self.play.setEnabled(False);self.submit_button.setEnabled(False)
        def toggle(self):
            if self.audio_error or not self.model:return
            if self.player.isPlaying():self.player.pause()
            else:self.player.play()
        def choose_file(self):
            p,_=QFileDialog.getOpenFileName(self,"选择 JSON 练习包","","JSON (*.json)")
            if p:self.set_deck(p)
        def set_deck(self,path):
            try: deck=load_deck(path)
            except ValueError as e:
                self.status.setText("未打开新练习："+str(e));return False
            self.player.stop();self.audio_error=False;self.model=Round(deck);self.groups=[]
            self.subtitle.setText(deck.title+"  /  "+("原创样题 · 合成语音" if deck.kind=="original" else "本地导入 · 来源待核"))
            self.status.setText("原文与解析在交卷后显示。本模式允许重听与调速。")
            self.block=QWidget();self.questions_layout=QVBoxLayout(self.block)
            try:
                with AttemptStore(db_path) as db: hist=db.history(deck.key)
            except sqlite3.Error:
                hist=[];self.status.setText("历史记录暂时不可读；请检查应用数据目录。")
            if hist:
                _,_,correct,total,wrong=hist[0]
                past="上次练习："+str(correct)+"/"+str(total)
                if wrong:past+="，错题 "+", ".join(str(i+1) for i in wrong)
                self.questions_layout.addWidget(self.label(past))
            for i,q in enumerate(deck.questions):
                self.questions_layout.addWidget(self.label(f"{i+1}. {q.prompt}"))
                group=QButtonGroup(self.block);self.groups.append(group)
                for j,c in enumerate(q.choices):
                    # Radio buttons do not wrap; render the option body as a wrapping label.
                    row=QHBoxLayout()
                    option=QRadioButton(chr(65+j));option.setAccessibleName(f"{i+1} {chr(65+j)} {c}")
                    group.addButton(option,j);row.addWidget(option)
                    row.addWidget(self.label(c),1);self.questions_layout.addLayout(row)
            self.questions_layout.addStretch(1);self.scroll.setWidget(self.block)
            self.play.setEnabled(True);self.submit_button.setEnabled(True)
            self.player.setSource(QUrl.fromLocalFile(str(deck.audio)))
            return True
        def submit(self):
            if not self.model or self.audio_error:return
            unanswered=[i+1 for i,g in enumerate(self.groups) if g.checkedId()<0]
            if unanswered:
                self.status.setText("还有未答题目："+", ".join(map(str,unanswered)));return
            if self.model.report is None:
                for i,g in enumerate(self.groups):self.model.choose(i,g.checkedId())
            result=self.model.submit()
            for g in self.groups:
                for b in g.buttons(): b.setEnabled(False)
            try:
                with AttemptStore(db_path) as db:db.save(result,int(time.time()))
            except sqlite3.Error:
                self.status.setText("暂未保存，答案仍保留；检查本地存储后可重试交卷。");return
            self.player.pause()
            q=self.model.deck.questions
            self.summary=self.label(f"练习成绩 {result.correct}/{result.total}（非官方成绩）")
            self.questions_layout.addWidget(self.summary)
            for i,t in enumerate(q):
                mark="错题" if i in result.wrong_questions else "答对"
                self.questions_layout.addWidget(self.label(f"{i+1}. {mark}｜正确选项 {chr(65+t.correct)}。{t.explanation}"))
            self.transcript=self.label("听力原文\n\n"+result.transcript)
            self.transcript.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.questions_layout.addWidget(self.transcript)
            self.submit_button.setEnabled(False)
            self.status.setText("成绩和错题已保存在本机，可重听对照原文。")
            self.scroll.ensureWidgetVisible(self.summary)
        def done(self,r):
            self.player.stop();super().done(r)
    return Dialog()

def smoke_test_listening(deck_path=DEMO, timeout_ms=5000, decoder_factory=None):
    import sys

    def emit(msg, err=False):
        stream = sys.stderr if err else sys.stdout
        if stream is not None:
            print(msg, file=stream)

    if type(timeout_ms) is not int or timeout_ms <= 0:
        emit("Qt offline listening smoke FAIL: 超时时间必须是正整数毫秒。", err=True)
        return 1
    try:
        deck = load_deck(deck_path)
    except ValueError as exc:
        emit(f"Qt offline listening smoke FAIL: {exc}", err=True)
        return 1
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtMultimedia import QAudioDecoder
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv[:1])
    dec = decoder_factory() if decoder_factory is not None else QAudioDecoder()
    loop = QEventLoop()
    samples = 0
    error = None
    done = False

    def finish(err=None):
        nonlocal error, done
        if done:
            return
        done = True
        error = err
        dec.stop()
        loop.quit()

    def on_buffer():
        nonlocal samples
        buf = dec.read()
        samples += buf.sampleCount()
        if samples > 0:
            finish(None)

    def on_finished():
        finish(None if samples > 0 else "未解码出任何音频采样。")

    def on_error(*_):
        finish(dec.errorString() or "音频解码失败。")

    dec.bufferReady.connect(on_buffer)
    dec.finished.connect(on_finished)
    dec.error.connect(on_error)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: finish(f"音频解码超时（>{timeout_ms} ms）。"))
    dec.setSource(QUrl.fromLocalFile(str(deck.audio)))
    timer.start(timeout_ms)
    dec.start()
    if not done:
        loop.exec()
    timer.stop()
    dec.stop()
    if error is None and samples > 0:
        emit(f"Qt offline listening smoke: {deck.audio.name} decoded {samples} samples PASS")
        return 0
    emit(f"Qt offline listening smoke FAIL: {error or '未收到音频采样。'}", err=True)
    return 1
