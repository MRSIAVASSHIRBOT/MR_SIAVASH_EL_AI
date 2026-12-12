# EL_AI Local Manim Explainer Renderer

This is an opt-in local video tool for making short, explanatory motion-graphics scenes. It uses [Manim Community Edition](https://github.com/ManimCommunity/manim), pinned to **0.22.1** (MIT). It does not run inside the Cloudflare Worker, during normal Telegram bot startup, or as an automatic response to user messages.

## Install

The repository's core installation stays unchanged. Install the optional extra only on a trusted render host:

~~~bash
python -m pip install -e ".[video-manim]"
python tools/manim_video/render.py --check
~~~

Manim requires native rendering dependencies. On Linux, follow the official [Manim installation guide](https://docs.manim.community/en/stable/installation/linux.html); typical prerequisites include Cairo, Pango and a working media encoder. On Windows, follow the official Windows setup rather than copying Linux package commands.

For consistent Persian text, install a Persian-capable font on the render machine, preferably **Vazirmatn** or **Noto Sans Arabic**. The scene uses Manim's Pango-backed Text objects and selects an installed font when available; it does not bundle font files. Manim documents Pango rendering for non-English scripts, including Arabic.

## Use

List the reviewed built-in scenes:

~~~bash
python tools/manim_video/render.py --list-scenes
~~~

Render a fast portrait preview:

~~~bash
python tools/manim_video/render.py \
  --scene deployment_pipeline \
  --quality preview \
  --output ./video-output/deployment_pipeline.mp4
~~~

Render the standard 720×1280 portrait version:

~~~bash
python tools/manim_video/render.py \
  --scene deployment_pipeline \
  --quality standard \
  --output ./video-output/deployment_pipeline.mp4 \
  --overwrite
~~~

The CLI:
- accepts only scene identifiers from the local registry (not arbitrary Python files);
- invokes Manim with an argument array and never uses a shell;
- enforces a render timeout, a 45-second scene-duration ceiling and a 120 MiB output ceiling;
- verifies MP4 dimensions and duration through PyAV before atomically writing the requested output;
- refuses to replace an existing file unless --overwrite is supplied.

## Current example scene

deployment_pipeline is a short Persian-first explanation of the release lifecycle:
1. The task text ("نوشتن کد") is visible before a checkmark appears on that same card.
2. Two labeled Git branches visibly join at a merge point.
3. A server rack powers on to represent Production deployment.
4. A monitor displays a heartbeat to represent live health monitoring.
5. The ending reinforces that passing tests is not the same as a verified release.

This template is an initial production baseline, not a claim that every generated scene will be publication-ready. Inspect the render at phone size, check Persian shaping on the target machine, and review the factual sequence before publishing.

## Extending the renderer

Add a Manim Scene under scenes/, register its fixed identifier and class in render.py, and add a focused test. Keep scene source reviewed and repository-owned; the public CLI intentionally does not import arbitrary caller-supplied scripts.

Generated MP4s should be kept outside Git history. When a render is ready for an eligible content draft, it can be handed to the existing owner-controlled media workflow (for example the OpenMontage import path); this tool itself never uploads or publishes anything.

## License and isolation

- Manim Community Edition 0.22.1: MIT; see the upstream [license](https://github.com/ManimCommunity/manim/blob/main/LICENSE).
- EL_AI's Manim integration code: part of this repository, under its repository license.
- Manim is an optional dependency and is not included in the Cloudflare Worker bundle.
- No remote render service, user-supplied Python, arbitrary shell command, or automatic Telegram publishing is added by this integration.
