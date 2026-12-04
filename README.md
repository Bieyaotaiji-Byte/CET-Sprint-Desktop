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

Linux 无桌面会话可执行离屏冒烟测试（`--smoke-test` 自动使用独立临时数据目录，不污染本机 `study.sqlite3`；`--smoke-test-listening` 校验内置 `demo_listening.json` 与 `.ogg` 离线解码）：

    QT_QPA_PLATFORM=offscreen QT_MEDIA_BACKEND=ffmpeg python cet_sprint.py --smoke-test
    QT_QPA_PLATFORM=offscreen QT_MEDIA_BACKEND=ffmpeg python cet_sprint.py --smoke-test-listening

## 本轮边界
仅实现背词、到期复习、错词复盘、本地导入与下方原创离线六级听力精练（`data/vocabulary-demo.tsv` 另提供可手动导入的 8 条自编示范词）。当前使用标明的固定间隔，未集成 FSRS；作文、真实套题、教程、遗忘曲线完整图表待实现。当前为源码与构建验证阶段，**尚未发布公开 GitHub Release 安装包**，也未提供 Apple Developer ID 签名/公证或 Windows 代码签名。

## 六级听力试用
点击「六级听力精练」。随附三道原创题和离线合成语音（FFmpeg/libflite，约 43 秒），不是考试真题，也不是官方评分。可以播放、暂停、拖进度、切换速度；答案与原文只在完整交卷后显示。成绩和错题题号保存在本机，重开同一练习会显示上一次结果。

本地包由 JSON 和同目录独立音频文件组成。字段与例子见 `demo_listening.json`；自备内容把 `kind` 改为 `imported`、音频写文件名、`correct` 用从 0 开始的选项索引。支持 Ogg、WAV、MP3、M4A、FLAC、Opus，实际解码取决于 Qt 的本机多媒体后端。程序不接网络音频或视频。

## Linux 运行库诊断
Linux 预览包仅面向 Ubuntu 24.04（x86_64）构建，不承诺兼容任意 Linux 发行版。若启动或点击听力时报缺少共享库（例如 `ImportError: libva-drm.so.2: cannot open shared object file`），可按 Ubuntu 24.04 最小依赖补齐并复检：

    sudo apt-get install -y libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0 libasound2t64 libva-drm2
    python -c "import PySide6.QtMultimedia; print('OK')"
    ldd "$(python -c 'import PySide6, pathlib; print(pathlib.Path(PySide6.__file__).parent / "Qt/lib/libQt6Multimedia.so.6")')" | grep "not found"

## 验证与发布状态
- 已验证：Linux 沙箱离屏源码单测、词卡冒烟、Qt FFmpeg 离线解码及 Linux 冻结目录正反例；GitHub Actions PR 候选（Run #47256827353）中 Windows x64 与 Intel macOS 构建冒烟通过，且 PR 上 `publish` 正确跳过。
- 待验证：Ubuntu 24.04 补齐 `libva-drm2` 后的 CI 重跑、Apple Silicon（`macos-26` arm64）CI 构建与冒烟、实体机扬声器试听与真实桌面启动。
- 未发布 / 未签名：当前**尚未发布公开 GitHub Release 安装包**，未提供下载链接，也未做 Apple Developer ID 签名/公证或 Windows 代码签名。
