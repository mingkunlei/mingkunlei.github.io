# Mingkun Lei — Personal Homepage & Research Blog

极简、零 Node、零第三方主题的个人主页与技术博客静态生成器（纯 Python + Jinja2 + 自托管 WOFF2 字体 + GitHub Actions 自动部署）。

## 目录结构

```text
.
├── build.py                      # 静态站点生成器 & 本地热重载预览服务器
├── site.yaml                     # 站点配置：自我介绍、链接、Research 论文列表
├── requirements.txt              # Python 最小依赖（pyyaml / markdown-it-py / pygments / jinja2）
├── posts/                        # 博客文章（每篇一个目录，图片与交互组件放同目录）
│   └── .gitkeep
├── templates/                    # Jinja2 模板（base / home / research / post / 404）
├── static/                       # 静态资源（style.css + 自托管 WOFF2 字体）
└── .github/workflows/deploy.yml  # GitHub Actions 自动构建并发布到 GitHub Pages
```

---

## 一、本地预览

首次在本地机器运行先装依赖：

```bash
pip install -r requirements.txt
```

启动本地热重载预览服务器（保存 `site.yaml`、`posts/`、`templates/` 或 `static/` 会自动增量重建，端口被占用时会自动顺延）：

```bash
python3 build.py --serve --port 8765
```

若需要预览 `draft: true` 的草稿文章：

```bash
python3 build.py --serve --port 8765 --drafts
```

仅执行一次静态构建（产物输出到 `dist/`，已被 `.gitignore` 忽略，不会提交到 Git）：

```bash
python3 build.py
```

---

## 二、如何创建新文章

### 1. 标准 Markdown 技术文章（推荐）

在 `posts/` 下新建目录，建议按 `YYYY-MM-DD-slug` 命名，并在其中创建 `index.md`：

```bash
mkdir -p posts/2026-12-20-my-topic
```

`posts/2026-12-20-my-topic/index.md` 模板：

```markdown
---
title: "文章中文标题"
date: 2026-12-20
card_style: "box"          # 可选：featured（加粗阴影框）| box（细灰框，默认）| plain（无框时间线行）
tags: ["Diffusion", "Infra"]
summary: "一句话摘要，将显示在首页时间线卡片与正文标题下方。"
# draft: true              # 取消注释则仅在 --drafts 模式下可见，不会发布上线
# badge: false             # 若想强制关闭自动 New 标签可设为 false
---

引言段落，支持行内公式 $O(N)$、块级公式以及自动边栏参考文献[^1]。

## 第一节标题

![Figure 1. 图片说明（同目录图片直接写文件名即可）。](fig1.png)

```python
def forward(x):
    return x
```

<!-- include: arch_diagram.html -->

[^1]: Author et al. "Paper Title." *Venue*. 2026.
```

#### 写作能力速查
- **自动 `New` 标签（近 30 天规则）**：不需要手动写 `badge: "New"`。构建时凡发布日期在 **最近 30 天内** 的文章会自动显示黄色 `New` 徽章，超过 30 天自动隐藏。
- **图片与资源**：直接放到该文章目录下（如 `posts/2026-12-20-my-topic/fig1.png`），正文中写 `![图注](fig1.png)` 会自动包装为 `<figure>` 与等宽图注。
- **数学公式**：默认使用本地自托管 **KaTeX**（`static/katex/`，零外链秒开），构建期自动保护 `$...$`、`$$...$$`、`\(...\)`、`\[...\]` 及裸 `\begin{equation}` / `\begin{align}` / `\begin{gather}` 环境；内置常用 ML 宏（`\E, \R, \N, \P, \Var, \Cov, \argmin, \argmax, \kl`），支持文章内 `\gdef` 跨公式复用及 front matter `macros:` 自定义宏。若单篇重度推导文章需要自动编号与 `\label` / `\eqref` 交叉引用，在 front matter 加一行 `math_engine: mathjax` 即可切换为 MathJax。
- **右侧边栏参考文献 + 文末完整列表**：使用标准 Markdown 脚注 `[^1]` 与 `[^1]: ...` 即可。宽屏阅读时会自动启用三栏（左目录 + 中正文 + 右侧边栏实时对齐文献），同时文末保留完整 `参考文献` 列表与回跳链接；窄屏自动收起右边栏。
- **嵌入宽幅模型架构图 / 交互组件**：在同目录写一个纯 HTML/SVG/JS 片段（如 `arch_diagram.html`），正文里写 `<!-- include: arch_diagram.html -->` 即可原样内联，内置 `.arch-panel`、`.seg`、`.tiles`、`.layers`、`.arch-inspector` 样式可直接复用。
- **可选字段**：front matter 还支持 `updated: 2026-12-25`、`assisted_by: "Gemini 4 Neon"`（显示在阅读时长之后）、`errata:`（勘误列表）和 `bibtex:`（一键复制引用块）。

### 2. 全自定义交互式 HTML 文章（`kimi-k3-roofline` 风格）

如果某篇文章需要完全自定义的宽幅交互可视化，可直接建 `posts/2026-12-20-arch-viz/index.html`（顶部仍保留 YAML front matter，可用 `article_css:` 与 `article_js:` 引入同目录专属脚本与样式）。

---

## 三、如何更新首页与 Research 论文

编辑 `site.yaml` 保存即可：

- **个人简介（`bio:`）**：支持悬浮中英文切换（`.hover-swap`），当前顶部姓名、简介中的姓名与学校均配置了零抖动中英文悬浮切换。
- **Research 论文（`papers:`）**：按时间倒序维护，支持三级视觉样式：
  - `style: "featured"` + `badge: "ICML 2026"`：一作已中稿论文（黑边 + 右下硬阴影 + 黄色会议标）；
  - `style: "box"`：共一预印本（极简浅灰细框）；
  - `style: "plain"`：非一作论文（无边框时间线条目，不强调）。

---

## 四、首次强制推送并清空 GitHub 仓库历史 Commit

> **注意**：下面步骤会彻底清空 `MingkunLei/MingkunLei.github.io` 仓库 `main` 分支原有的所有历史 commit 与旧 Hugo 文件，仅保留新站的干净初始提交。如需留档，请先自行备份。

### 第 1 步：在项目目录初始化全新 Git 历史并强制推送

```bash
cd /data/tmp/mingkun-blog   # 或你拷贝到本机的项目目录

# 1. 确保不在旧仓库中，全新初始化单分支 main（无任何旧历史）
rm -rf .git
git init -b main

# 2. 暂存全部源码（.gitignore 会自动排除 dist/ 和 __pycache__/）
git add -A
git commit -m "Initial commit: personal homepage and research blog"

# 3. 关联远程仓库并强制覆盖 main 分支（彻底清除线上所有旧 commit）
git remote add origin git@github.com:MingkunLei/MingkunLei.github.io.git
git push --force -u origin main
```

*(若使用 HTTPS 协议，将 remote 地址换成 `https://github.com/MingkunLei/MingkunLei.github.io.git` 即可；如果旧仓库还有其他多余分支或 tag，也可在 GitHub 网页或执行 `git push origin --delete <old-branch>` 清理。)*

### 第 2 步：在 GitHub 仓库开启 GitHub Actions 部署（仅需一次）

1. 打开 `https://github.com/MingkunLei/MingkunLei.github.io/settings/pages`；
2. 在 **Build and deployment → Source** 中，将部署源改为 **`GitHub Actions`**；
3. 打开仓库 **Actions** 页面，确认 `Deploy Blog to GitHub Pages` 运行变绿（若首次切换尚未自动触发，点击右侧 **Run workflow** 手动运行一次即可）。

约 20 秒后访问 `https://mingkunlei.github.io` 与 `https://mingkunlei.github.io/research/` 即可看到新站。

### 第 3 步：之后的日常更新

此后每次写完新文章或修改 `site.yaml`，只需常规提交并推送：

```bash
git add -A
git commit -m "Add post: xxx"
git push
```

GitHub Actions 会自动运行 `python3 build.py` 并将最新站点发布上线，无需再手动构建或管理 `dist/` / `public/`。

---

## Credits & Colophon

- **Design Inspiration**: Visual layout and reading experience inspired by [Physical Intelligence](https://www.pi.website/), [Thinking Machines Lab](https://thinkingmachines.ai/), and [kimi-k3-roofline](https://anijain2305.github.io/posts/kimi-k3-roofline/). All HTML templates, CSS stylesheets, and the Python static generator in this repository are written from scratch.
- **Typography**: Self-hosted open-source fonts licensed under the SIL Open Font License (OFL 1.1): [Newsreader](https://github.com/productiontype/Newsreader), [IBM Plex Mono](https://github.com/IBM/plex), and [IBM Plex Sans](https://github.com/IBM/plex).
