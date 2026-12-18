"""Record a narrated 720p HD walkthrough video of the deployed MarketMind AI app.

Uses:
- macOS `say` + `afconvert` to synthesize clean per-scene WAV voiceover segments
- Playwright + installed Brave Browser to record 1280x720 WebM video of the live Cloud Run UI
- `imageio-ffmpeg` to mux video + narration into `demo/marketmind_demo.mp4`
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import wave

import imageio_ffmpeg

REPO_ROOT_PRE = Path(__file__).resolve().parent.parent
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(REPO_ROOT_PRE / ".toolchain/pw-browsers"))

from playwright.sync_api import sync_playwright

APP_URL = "https://marketmind-web-ylt326l4rq-el.a.run.app"
BRAVE_BIN = "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"
VOICE = "Samantha"
VOICE_RATE = "182"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "demo"
RAW_VIDEO_DIR = DEMO_DIR / "raw_video"
AUDIO_TMP_DIR = DEMO_DIR / "audio_tmp"
OUT_MP4 = DEMO_DIR / "marketmind_demo.mp4"
OUT_THUMB = DEMO_DIR / "marketmind_thumbnail.png"

SCENES = [
    (
        "scene1_intro",
        "Welcome to MarketMind AI, an event-driven quantitative research workbench and live trading co-pilot for twenty NSE NIFTY 50 large caps. "
        "Here on the live Cloud Run deployment, Gemini 3.8 Flash continuously classifies corporate announcements and news headlines, "
        "while every return, volume ratio, transaction cost, and exit signal is computed deterministically in Python.",
    ),
    (
        "scene2_desk",
        "In Tab 1, the Live Trade Desk answers what to buy, when to enter, and when to pull out. "
        "Traders configure their max bearable loss percent, peak-reached profit-lock arming threshold, trailing pullback trigger, and news lookback window. "
        "Let's track a paper trade on a top setup and open the interactive What-If simulator. "
        "As the simulated stock climbs past two percent, Trailing Profit-Lock arms automatically. "
        "When price pulls back from its peak, MarketMind immediately flags Sell Now to lock profit, "
        "and if price breaches the hard stop-loss, it issues a red Sell Now alert. Let's remove the sample paper trade to leave the desk clean.",
    ),
    (
        "scene3_watchlist",
        "Tab 2 displays the twenty NSE watchlist stocks with fifteen-second live prices, Nifty 50 relative momentum, twenty-day volatility, abnormal volume, and extracted catalyst counts.",
    ),
    (
        "scene4_events",
        "Tab 3 streams thousands of deduplicated, Gemini-structured corporate events aligned to exact NSE sessions, enforcing a strict fifteen-thirty IST post-close rule to eliminate look-ahead bias.",
    ),
    (
        "scene5_study",
        "Clicking any event opens Tab 4, computing market-model abnormal returns and CAR significance tests strictly prior to the headline. "
        "We can also request a grounded Gemini explanation that cites exact pre-computed metrics and statistical caveats.",
    ),
    (
        "scene6_backtest_risk",
        "Finally, Tab 5 runs an out-of-sample backtest with full Indian delivery charges including STT, stamp duty, GST, and DP fees, "
        "while Tab 6 transparently documents survivorship bias, feed limits, and research-only disclosures. Thanks for watching MarketMind AI.",
    ),
]


def synthesize_audio(scenes: list[tuple[str, str]], out_wav: Path, pause_sec: float = 0.55) -> dict[str, float]:
    """Generate per-scene WAV files via macOS `say` + `afconvert`, concatenate with pauses, and return scene durations."""
    AUDIO_TMP_DIR.mkdir(parents=True, exist_ok=True)
    durations: dict[str, float] = {}
    pcm_chunks: list[bytes] = []
    params: tuple | None = None

    for key, text in scenes:
        aiff_path = AUDIO_TMP_DIR / f"{key}.aiff"
        wav_path = AUDIO_TMP_DIR / f"{key}.wav"
        subprocess.run(
            ["/usr/bin/say", "-v", VOICE, "-r", VOICE_RATE, "-o", str(aiff_path), text],
            check=True,
        )
        subprocess.run(
            ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@22050", "-c", "1", str(aiff_path), str(wav_path)],
            check=True,
        )
        with wave.open(str(wav_path), "rb") as wf:
            if params is None:
                params = wf.getparams()
            n_frames = wf.getnframes()
            fr = wf.getframerate()
            pcm_chunks.append(wf.readframes(n_frames))
            silence_frames = int(fr * pause_sec)
            pcm_chunks.append(b"\x00\x00" * silence_frames)
            durations[key] = (n_frames / float(fr)) + pause_sec

    assert params is not None
    with wave.open(str(out_wav), "wb") as out_wf:
        out_wf.setnchannels(params.nchannels)
        out_wf.setsampwidth(params.sampwidth)
        out_wf.setframerate(params.framerate)
        out_wf.writeframes(b"".join(pcm_chunks))
    return durations


def pace_scene(start_t: float, target_dur: float) -> None:
    remaining = target_dur - (time.perf_counter() - start_t)
    if remaining > 0.1:
        time.sleep(remaining)


def set_react_range_value(page, locator, value: float) -> None:
    locator.evaluate(
        """(el, val) => {
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
            setter.call(el, String(val));
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        value,
    )


def ensure_clean_open_positions() -> None:
    """Guarantee no leftover demo position remains open on the live Cloud Run app."""
    try:
        data = json.loads(urllib.request.urlopen(f"{APP_URL}/api/trader/desk", timeout=15).read().decode())
        for pos in data.get("open_positions", []):
            req = urllib.request.Request(f"{APP_URL}/api/trader/positions/{pos['id']}", method="DELETE")
            urllib.request.urlopen(req, timeout=15).read()
    except Exception:
        pass


def main() -> None:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    if RAW_VIDEO_DIR.exists():
        shutil.rmtree(RAW_VIDEO_DIR)
    RAW_VIDEO_DIR.mkdir(parents=True, exist_ok=True)

    narration_wav = DEMO_DIR / "narration.wav"
    durations = synthesize_audio(SCENES, narration_wav, pause_sec=0.55)
    print("Synthesized audio scene durations (s):", {k: round(v, 2) for k, v in durations.items()})

    video_path: Path | None = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = browser.new_context(
                viewport={"width": 1280, "height": 720},
                record_video_dir=str(RAW_VIDEO_DIR),
                record_video_size={"width": 1280, "height": 720},
            )
            page = context.new_page()

            # SCENE 1: Intro & Status Strip
            t0 = time.perf_counter()
            page.goto(APP_URL, wait_until="networkidle", timeout=45000)
            if page.locator("text=API Error:").is_visible():
                page.reload(wait_until="networkidle", timeout=45000)
            page.get_by_text("Your Risk Management Rules").wait_for(timeout=20000)
            time.sleep(0.8)
            page.screenshot(path=str(OUT_THUMB))
            page.mouse.wheel(0, 120)
            pace_scene(t0, durations["scene1_intro"])

            # SCENE 2: Trade Desk — Risk Rules, Track Paper Buy, What-If Simulator, Cleanup
            t0 = time.perf_counter()
            page.evaluate("window.scrollTo({ top: 340, behavior: 'smooth' })")
            time.sleep(2.5)
            page.evaluate("window.scrollTo({ top: 900, behavior: 'smooth' })")
            time.sleep(1.5)
            track_btn = page.locator("button:has-text('Track / Buy @')").first
            track_btn.scroll_into_view_if_needed()
            track_btn.click()
            what_if_btn = page.get_by_role("button", name="Test What-If Price").first
            what_if_btn.wait_for(timeout=15000)
            page.evaluate("window.scrollTo({ top: 680, behavior: 'smooth' })")
            time.sleep(0.8)
            what_if_btn.click()
            slider = page.locator("input[type='range']").last
            slider.wait_for(timeout=10000)
            s_min = float(slider.get_attribute("min") or 100)
            s_max = float(slider.get_attribute("max") or 200)
            entry_approx = s_min / 0.88
            time.sleep(1.2)
            # Arm peak at +5%
            set_react_range_value(page, slider, round(entry_approx * 1.05, 1))
            time.sleep(2.2)
            # Pull back -3% from peak -> triggers SELL NOW — Lock Profit
            set_react_range_value(page, slider, round(entry_approx * 1.015, 1))
            time.sleep(2.5)
            # Drop below -4.5% -> triggers SELL NOW — Max Loss Limit Hit
            set_react_range_value(page, slider, round(max(s_min, entry_approx * 0.955), 1))
            time.sleep(2.2)
            # Cleanly remove temporary paper position
            remove_btn = page.get_by_role("button", name="Remove").first
            remove_btn.click()
            time.sleep(1.2)
            pace_scene(t0, durations["scene2_desk"])

            # SCENE 3: Watchlist
            t0 = time.perf_counter()
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            page.locator("button:has-text('2. Watchlist')").click()
            page.get_by_text("RELIANCE").first.wait_for(timeout=15000)
            time.sleep(1.8)
            page.evaluate("window.scrollTo({ top: 520, behavior: 'smooth' })")
            time.sleep(2.0)
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            pace_scene(t0, durations["scene3_watchlist"])

            # SCENE 4: Event Feed
            t0 = time.perf_counter()
            page.locator("button:has-text('3. Event Feed')").click()
            page.locator("text=AbnVol:").first.wait_for(timeout=15000)
            time.sleep(2.0)
            page.evaluate("window.scrollTo({ top: 450, behavior: 'smooth' })")
            time.sleep(2.0)
            pace_scene(t0, durations["scene4_events"])

            # SCENE 5: Event Study & Grounded Gemini Explanation
            t0 = time.perf_counter()
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            time.sleep(0.5)
            page.locator("text=AbnVol:").first.click()
            page.get_by_text("Market-Model CAR Curve").wait_for(timeout=20000)
            time.sleep(1.5)
            explain_btn = page.locator("button:has-text('Explain')").first
            if explain_btn.is_visible():
                explain_btn.click()
                try:
                    page.locator("div:has-text('Grounded Research Explanation') ul li").first.wait_for(timeout=20000)
                except Exception:
                    pass
            time.sleep(1.5)
            page.evaluate("window.scrollTo({ top: 420, behavior: 'smooth' })")
            pace_scene(t0, durations["scene5_study"])

            # SCENE 6: Strategy Backtest & OOS + Risk Disclosures
            t0 = time.perf_counter()
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            page.locator("button:has-text('5. Strategy Backtest')").click()
            page.get_by_text("Out-of-Sample").first.wait_for(timeout=25000)
            time.sleep(2.0)
            page.evaluate("window.scrollTo({ top: 460, behavior: 'smooth' })")
            time.sleep(3.5)
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            page.locator("button:has-text('6. Risk Profile')").click()
            page.get_by_text("Methodological Disclosures & Risk Profile").wait_for(timeout=10000)
            pace_scene(t0, durations["scene6_backtest_risk"])

            video = page.video
            context.close()
            if video:
                video_path = Path(video.path())
            browser.close()
    finally:
        ensure_clean_open_positions()

    if not video_path or not video_path.exists():
        raise RuntimeError("Playwright failed to save raw recorded video.")

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [
            ffmpeg_exe,
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(narration_wav),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "medium",
            "-crf",
            "22",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(OUT_MP4),
        ],
        check=True,
    )

    shutil.rmtree(RAW_VIDEO_DIR, ignore_errors=True)
    shutil.rmtree(AUDIO_TMP_DIR, ignore_errors=True)
    if narration_wav.exists():
        narration_wav.unlink()

    print(f"Saved narrated demo video: {OUT_MP4} ({OUT_MP4.stat().st_size / (1024 * 1024):.2f} MB)")
    print(f"Saved thumbnail: {OUT_THUMB}")


if __name__ == "__main__":
    main()
