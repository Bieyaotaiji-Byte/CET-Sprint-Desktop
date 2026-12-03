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

## 本轮边界
仅实现背词、到期复习、错词复盘和导入。当前使用标明的固定间隔，未集成 FSRS；听力、作文、套题、教程、遗忘曲线完整图表及平台安装包待实现。现在发布的是源码验证版。
