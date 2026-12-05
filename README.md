# CET Sprint · 四六级离线桌面试用版

可运行的 PySide6 桌面词卡试用版。与 Gemini 视觉稿不同，本版本有真实的本地导入、复习调度及错词记录，不是网站，也不要求登录或启动服务。

## 启动
Python 3.11+。先安装一次依赖，之后运行应用不联网：

    python -m pip install -r requirements.txt
    python cet_sprint.py

点「导入演示词」可体验；选 CET4 / CET6 后，先回忆再打开释义。空格揭晓，1–4 记录复习反馈。选「错词复盘」找回此前忘记的卡片。用户数据写在系统应用数据目录中的 SQLite 文件。

## 导入
UTF-8 TSV 或 CSV，列名 `level,word,ipa,gloss_line,source,pdf_page`。level 和 word 必需；支持 CET4/CET6。文件上限 16 MB。去重按等级和不区分大小写的词头；词条缺释义时可由后续导入补全，不抹去进度。缺释义的真实材料不能被当成权威释义。试导入的私有词条与原资料不会进入源码仓库或发行包。

## 验证

    python -m unittest -v

Linux 无桌面会话可用临时用户目录执行 GUI 冒烟测试：

    XDG_DATA_HOME="$(mktemp -d)" QT_QPA_PLATFORM=offscreen python cet_sprint.py --smoke-test

带听力多媒体回归测试的离屏执行方式：

    QT_QPA_PLATFORM=offscreen QT_MEDIA_BACKEND=ffmpeg CET_REQUIRE_QT=1 XDG_DATA_HOME="$(mktemp -d)" python -m unittest -v

## 本轮边界
仅实现背词、到期复习、错词复盘和导入。当前使用标明的固定间隔，未集成 FSRS；另提供下方的原创离线听力练习；作文、真实套题、教程、FSRS、遗忘曲线完整图表及平台安装包待实现。现在发布的是源码验证版。

## 六级听力试用
点击「六级听力精练」。随附三道原创题和离线合成语音（FFmpeg/libflite，约 43 秒），不是考试真题，也不是官方评分。可以播放、暂停、拖进度、切换速度；答案与原文只在完整交卷后显示。成绩和错题题号保存在本机，重开同一练习会显示上一次结果。

未交卷时，已选答案与音频进度按练习包指纹存为本机草稿；切包或重开同一练习时，待新音频实际就绪且可定位后再恢复进度，其间不自动播放也不覆写持久草稿。点「清除草稿并重开」可显式放弃草稿。交卷成功时保存成绩与删除草稿在同一事务中完成，草稿不再出现；未答完或本地存储失败时保留草稿，可重试交卷。

本地包由 JSON 和同目录独立音频文件组成。字段与例子见 `demo_listening.json`；自备内容把 `kind` 改为 `imported`、音频写文件名、`correct` 用从 0 开始的选项索引。支持 Ogg、WAV、MP3、M4A、FLAC、Opus，实际解码取决于 Qt 的本机多媒体后端。程序不接网络音频或视频。

已验证：Linux 云端的 Qt 解码与离屏界面流程（含短演示切长 WAV 续播、同 URL 重开、快速切包、清草稿、交卷与坏音频恢复）。该环境没有音频输出设备，未做实际扬声器试听；macOS、Windows 安装版尚未验证。
