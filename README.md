# Mingkun Lei

Source for [mingkunlei.github.io](https://mingkunlei.github.io) — a minimal static personal homepage and research site built with Python, Jinja2, and self-hosted fonts/KaTeX.

## Usage

```bash
pip install -r requirements.txt
python3 build.py --serve --port 8765   # local preview with auto-rebuild
python3 build.py                       # build into dist/
```

- **Homepage & Research**: edit `site.yaml`.
- **New post**: create `posts/YYYY-MM-DD-slug/index.md` (place figures or `<!-- include: xxx.html -->` widgets in the same folder).
- **Deploy**: pushing to `main` triggers `.github/workflows/deploy.yml` to build and publish to GitHub Pages.

## Credits

- Visual design and reading layout inspired by [Physical Intelligence](https://www.pi.website/), [Thinking Machines Lab](https://thinkingmachines.ai/), and [kimi-k3-roofline](https://anijain2305.github.io/posts/kimi-k3-roofline/). Templates, stylesheets, and build scripts are written from scratch.
- Self-hosted typography under SIL OFL 1.1: [Newsreader](https://github.com/productiontype/Newsreader), [IBM Plex Mono](https://github.com/IBM/plex), [IBM Plex Sans](https://github.com/IBM/plex), and [KaTeX](https://katex.org/).

## License

Copyright © Mingkun Lei. All rights reserved.
