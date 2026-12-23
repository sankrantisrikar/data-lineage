"""Record the guided demo from a real local run. Takes about two minutes, on purpose.

  python -m scripts.record_demo

Produces, all from the same run:
  docs/media/map.png           screenshot of the first step
  docs/media/demo.mp4, .gif    the walkthrough video
  docs/demo/                   static replay of the server's responses (no server needed)

Refuses to run with uncommitted code, so the commit written into the replay is the code that ran.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

import imageio_ffmpeg
from playwright.sync_api import Browser, Error, Playwright, sync_playwright

from lineage.server import STATIC, start

ROOT = Path(__file__).resolve().parent.parent
MEDIA, REPLAY = ROOT / "docs" / "media", ROOT / "docs" / "demo"
SIZE = {"width": 1366, "height": 850}
READ_SECONDS = [10, 10, 11, 11, 9, 8, 12]  # time to read each step before the next click


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def open_browser(p: Playwright) -> Browser:
    try:
        return p.chromium.launch()
    except Error:
        return p.chromium.launch(channel="chrome")


def every_question(shop: dict) -> list[str]:
    """Everything the page can ask, except for SQL that a visitor types."""
    traces = [{"table": table["name"], "column": column} for table in shop["tables"] for column in table["columns"]]
    failures = [{"table": fault["table"], "kind": fault["kind"], "column": fault["column"] or ""}
                for fault in shop["faults"]]
    examples = [{"sql": sql} for sql in shop["examples"].values()]
    asked = [("trace", ask) for ask in traces] + [("break", ask) for ask in failures]
    asked += [("analyse", ask) for ask in examples]
    return ["api/warehouse", "api/evidence", *(f"api/{name}?{urlencode(ask)}" for name, ask in asked)]


def build_replay(responses: dict, commit: str) -> None:
    if REPLAY.exists():
        shutil.rmtree(REPLAY)
    shutil.copytree(STATIC, REPLAY)
    page = REPLAY / "index.html"
    html = page.read_text()
    for live, replay in [
        ('name="page-mode" content="live"', 'name="page-mode" content="replay"'),
        ('id="replay-notice" hidden></div>', 'id="replay-notice">Recorded replay: saved answers.</div>'),
    ]:
        assert html.count(live) == 1
        html = html.replace(live, replay)
    page.write_text(html)
    data = {"recorded_at": datetime.now(UTC).isoformat(timespec="seconds"), "commit": commit, "responses": responses}
    (REPLAY / "replay.json").write_text(json.dumps(data, separators=(",", ":")) + "\n")


def encode(video: Path) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    start_command = [ffmpeg, "-y", "-loglevel", "error", "-i", str(video)]
    subprocess.run([*start_command, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-movflags", "+faststart",
                    str(MEDIA / "demo.mp4")], check=True)
    subprocess.run([*start_command, "-vf",
                    "fps=1.5,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=none:diff_mode=rectangle", str(MEDIA / "demo.gif")], check=True)


def walk(page) -> None:
    page.locator("#guide-start:enabled").click()
    for step, seconds in enumerate(READ_SECONDS, start=1):
        page.get_by_text(f"Step {step} of {len(READ_SECONDS)}").wait_for()
        page.locator("#guide-next:enabled").wait_for()
        page.wait_for_timeout(1000)
        if step == 1:
            page.screenshot(path=MEDIA / "map.png")
        page.wait_for_timeout(seconds * 1000)
        if step < len(READ_SECONDS):
            page.locator("#guide-next").hover()
            page.wait_for_timeout(300)
            page.locator("#guide-next").click()


def main() -> None:
    if git("status", "--porcelain", "--", "lineage", "scripts", "warehouse", "results"):
        raise SystemExit("Commit your code first, so the recording can name the commit it shows.")
    commit = git("rev-parse", "--short", "HEAD")
    MEDIA.mkdir(parents=True, exist_ok=True)
    server = start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    link = f"http://127.0.0.1:{server.server_port}/"
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
        browser = open_browser(p)
        asker = p.request.new_context(timeout=60_000)
        shop = asker.get(link + "api/warehouse").json()
        responses = {}
        for question in every_question(shop):
            answer = asker.get(link + question)
            assert answer.ok, question
            responses[question] = answer.json()
        context = browser.new_context(viewport=SIZE, record_video_dir=folder, record_video_size=SIZE)
        page = context.new_page()
        page.goto(link)
        page.wait_for_selector("body[data-state=ready]")
        page.wait_for_timeout(1500)
        walk(page)
        context.close()
        browser.close()
        encode(next(Path(folder).glob("*.webm")))
    server.shutdown()
    server.server_close()
    build_replay(responses, commit)
    print(f"Recorded at commit {commit}. Wrote {MEDIA} and {REPLAY}")


if __name__ == "__main__":
    main()
