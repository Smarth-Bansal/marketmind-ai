"""Record a tightly audio-synced, loud, interactive 720p HD live demo of MarketMind AI.

Key upgrades:
- Studio neural narration via Gemini 3.8 Flash TTS (`gemini-3.8-flash-tts` on `v1beta`),
  with automatic fallback to macOS `say` if needed.
- Pre-loads the live Cloud Run dashboard BEFORE starting the video timeline (`ffmpeg -ss` trim),
  eliminating initial blank/loading frames completely.
- Injects a visible glowing cursor + click ripple so viewers can follow every live interaction,
  even during weekend NSE market close (refreshing live cache, saving risk rules, filtering Buy Setups,
  opening a paper position, animating the What-If exit simulator across +5% profit-lock arming,
  pullback profit-lock trigger, and -4.2% max-loss stop, inspecting Watchlist, filtering M&A events,
  rendering a live Grounded Gemini Event Explanation, and running the Indian-cost OOS Backtest).
- Sample-accurate per-beat audio placement using actual `perf_counter()` UI timestamps + EBU R128
  broadcast loudness normalization (`loudnorm=I=-14:TP=-1.5:LRA=11`, 44.1 kHz stereo AAC).
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import wave

from dotenv import dotenv_values
from google import genai
import imageio_ffmpeg

REPO_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(REPO_ROOT / ".toolchain/pw-browsers"))

from playwright.sync_api import Page, sync_playwright  # noqa: E402

APP_URL = "https://marketmind-web-ylt326l4rq-el.a.run.app"
DEMO_DIR = REPO_ROOT / "demo"
RAW_VIDEO_DIR = DEMO_DIR / "raw_video"
AUDIO_TMP_DIR = DEMO_DIR / "audio_tmp"
OUT_MP4 = DEMO_DIR / "marketmind_demo.mp4"
OUT_THUMB = DEMO_DIR / "marketmind_thumbnail.png"
SAMPLE_RATE = 44100

BEATS: list[tuple[str, str]] = [
    (
        "beat01_intro",
        "Welcome to MarketMind AI, an event-driven quantitative research workbench and live risk co-pilot for twenty NSE NIFTY 50 equities. "
        "Even on the weekend when NSE cash trading is closed, our Cloud Run workbench stays live—classifying corporate filings with Gemini while computing every return, volume ratio, and exit signal deterministically in Python.",
    ),
    (
        "beat02_risk_rules",
        "In Tab 1, traders configure strict risk guardrails before placing any trade: a three percent max bearable loss, a two percent profit-lock activation threshold, and a one-point-five percent pullback trigger, saved directly to cloud storage.",
    ),
    (
        "beat03_open_position",
        "Filtering Live Trade Ideas to Buy Setups isolates stocks backed by fresh catalysts and abnormal volume. "
        "Let's track a paper position on a live setup and open the interactive What-If simulator to stress-test intraday price swings right over the weekend.",
    ),
    (
        "beat04_whatif_arm",
        "Watch as we simulate a five percent rally above entry: the moment gains cross two percent, MarketMind automatically arms the green Trailing Profit-Lock floor right beneath the new peak.",
    ),
    (
        "beat05_whatif_pullback",
        "When price pulls back more than one-point-five percent off that peak, the advisor immediately triggers an amber Sell Now alert, locking in net profit before a winning breakout reverses.",
    ),
    (
        "beat06_whatif_stoploss",
        "And if the stock drops past our three percent max loss limit, a pulsing red Sell Now stop-loss alert fires immediately, accounting for statutory Indian delivery charges. Let's remove this test trade to keep the desk clean.",
    ),
    (
        "beat07_watchlist",
        "Tab 2 monitors all twenty NIFTY 50 large caps with fifteen-second quote polling, twenty-day relative momentum versus Nifty 50, annualized volatility, and causal abnormal volume.",
    ),
    (
        "beat08_events",
        "Tab 3 filters over four thousand deduplicated corporate events classified blindly by Gemini. "
        "Filtering for positive M and A catalysts shows exact session alignment under NSE's three-thirty PM IST cutoff, preventing post-close look-ahead bias.",
    ),
    (
        "beat09_study_explain",
        "Selecting an event opens Tab 4, computing market-model CAR curves and Wilcoxon significance tests strictly prior to the headline, while Gemini generates a live research brief grounded purely in those computed Python metrics.",
    ),
    (
        "beat10_backtest",
        "Tab 5 runs a chronological out-of-sample backtest entering strictly at next-day open prices and deducting Indian STT, stamp duty, GST, and DP fees—proving why realistic cost modeling and selective filtering are essential.",
    ),
    (
        "beat11_outro",
        "Finally, Tab 6 transparently documents survivorship bias, feed limits, and research-only disclosures. Thank you for watching MarketMind AI.",
    ),
]

CURSOR_INIT_JS = """
(() => {
  const installCursor = () => {
    if (document.getElementById('__mm_cursor')) return;
    const c = document.createElement('div');
    c.id = '__mm_cursor';
    Object.assign(c.style, {
      position: 'fixed',
      left: '640px',
      top: '360px',
      width: '22px',
      height: '22px',
      borderRadius: '50%',
      background: 'rgba(56, 189, 248, 0.35)',
      border: '2.5px solid #38bdf8',
      boxShadow: '0 0 14px rgba(56, 189, 248, 0.85)',
      pointerEvents: 'none',
      zIndex: '2147483647',
      transform: 'translate(-50%, -50%)',
      transition: 'left 0.22s cubic-bezier(0.22,1,0.36,1), top 0.22s cubic-bezier(0.22,1,0.36,1), transform 0.12s ease',
    });
    document.body.appendChild(c);

    window.addEventListener('mousemove', (e) => {
      c.style.left = e.clientX + 'px';
      c.style.top = e.clientY + 'px';
    }, true);

    window.addEventListener('mousedown', (e) => {
      c.style.transform = 'translate(-50%, -50%) scale(0.72)';
      const r = document.createElement('div');
      Object.assign(r.style, {
        position: 'fixed',
        left: e.clientX + 'px',
        top: e.clientY + 'px',
        width: '14px',
        height: '14px',
        borderRadius: '50%',
        border: '2px solid #34d399',
        pointerEvents: 'none',
        zIndex: '2147483646',
        transform: 'translate(-50%, -50%) scale(1)',
        opacity: '0.95',
        transition: 'transform 0.45s ease-out, opacity 0.45s ease-out',
      });
      document.body.appendChild(r);
      requestAnimationFrame(() => {
        r.style.transform = 'translate(-50%, -50%) scale(3.4)';
        r.style.opacity = '0';
      });
      setTimeout(() => r.remove(), 500);
    }, true);

    window.addEventListener('mouseup', () => {
      c.style.transform = 'translate(-50%, -50%) scale(1)';
    }, true);
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', installCursor);
  } else {
    installCursor();
  }
})();
"""


def get_gemini_key() -> str:
    cfg = dotenv_values(REPO_ROOT / ".env")
    return (cfg.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()


def synthesize_beats(beats: list[tuple[str, str]], ffmpeg_exe: str) -> dict[str, tuple[Path, float]]:
    """Synthesize each beat to 44.1 kHz 16-bit mono PCM WAV via Gemini 3.8 Flash TTS (fallback: macOS say)."""
    AUDIO_TMP_DIR.mkdir(parents=True, exist_ok=True)
    api_key = get_gemini_key()
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"}) if api_key else None

    out: dict[str, tuple[Path, float]] = {}
    for key, text in beats:
        raw_path = AUDIO_TMP_DIR / f"{key}_raw.wav"
        norm_path = AUDIO_TMP_DIR / f"{key}_44k.wav"

        used_gemini = False
        if client is not None:
            for model_id in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
                try:
                    interaction = client.interactions.create(
                        model=model_id,
                        input=[
                            {
                                "type": "user_input",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": text,
                                        "annotations": [
                                            {
                                                "type": "speech_metadata",
                                                "style": "confident, crisp, energetic fintech presenter",
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                        response_format={"type": "audio"},
                        generation_config={"speech_config": [{"voice": "Kore"}]},
                    )
                    if interaction.output_audio and interaction.output_audio.data:
                        raw_path.write_bytes(base64.b64decode(interaction.output_audio.data))
                        used_gemini = True
                        print(f"  [TTS:{model_id}] {key} synthesized.", flush=True)
                        break
                except Exception as exc:
                    print(f"  [TTS:{model_id}] warning on {key}: {exc}", flush=True)
                    time.sleep(1.0)

        if not used_gemini:
            aiff_path = AUDIO_TMP_DIR / f"{key}.aiff"
            subprocess.run(["/usr/bin/say", "-v", "Samantha", "-r", "184", "-o", str(aiff_path), text], check=True)
            raw_path = aiff_path
            print(f"  [TTS:macOS-say] {key} synthesized.", flush=True)

        # Normalize sample rate & trim trailing/leading dead silence per clip
        subprocess.run(
            [
                ffmpeg_exe,
                "-y",
                "-i",
                str(raw_path),
                "-af",
                "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-48dB,areverse,silenceremove=start_periods=1:start_silence=0.08:start_threshold=-48dB,areverse",
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(norm_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        with wave.open(str(norm_path), "rb") as wf:
            dur = wf.getnframes() / float(wf.getframerate())
        out[key] = (norm_path, dur)
    return out


def build_synced_master_wav(
    beat_files: dict[str, tuple[Path, float]],
    beat_starts: dict[str, float],
    total_duration: float,
    out_wav: Path,
) -> None:
    """Place each beat's PCM samples at the exact recorded UI timestamp (`beat_starts[key]`)."""
    total_samples = int((total_duration + 1.0) * SAMPLE_RATE)
    timeline = bytearray(total_samples * 2)  # 16-bit little-endian mono

    cursor_sample = 0
    for key, (wav_path, _) in beat_files.items():
        start_sec = max(0.0, beat_starts.get(key, 0.0))
        start_sample = max(cursor_sample, int(start_sec * SAMPLE_RATE))
        with wave.open(str(wav_path), "rb") as wf:
            pcm = wf.readframes(wf.getnframes())
        n_samples = len(pcm) // 2
        end_sample = start_sample + n_samples
        if end_sample * 2 > len(timeline):
            timeline.extend(b"\x00" * (end_sample * 2 - len(timeline)))
        timeline[start_sample * 2 : end_sample * 2] = pcm
        cursor_sample = end_sample + int(0.12 * SAMPLE_RATE)

    with wave.open(str(out_wav), "wb") as out_wf:
        out_wf.setnchannels(1)
        out_wf.setsampwidth(2)
        out_wf.setframerate(SAMPLE_RATE)
        out_wf.writeframes(bytes(timeline))


def move_and_click(page: Page, locator, pause_before: float = 0.28, pause_after: float = 0.35) -> None:
    el = locator.first
    el.scroll_into_view_if_needed(timeout=10000)
    time.sleep(0.15)
    box = el.bounding_box()
    if box:
        cx = box["x"] + box["width"] * 0.5
        cy = box["y"] + box["height"] * 0.5
        page.mouse.move(cx, cy, steps=14)
        time.sleep(pause_before)
        page.mouse.click(cx, cy)
    else:
        el.click()
    time.sleep(pause_after)


def animate_slider(page: Page, slider_loc, start_val: float, end_val: float, duration_sec: float = 1.6, steps: int = 18) -> None:
    slider = slider_loc.first
    slider.scroll_into_view_if_needed()
    box = slider.bounding_box()
    s_min = float(slider.get_attribute("min") or 100.0)
    s_max = float(slider.get_attribute("max") or 200.0)
    span = max(s_max - s_min, 0.01)

    for i in range(1, steps + 1):
        val = round(start_val + (end_val - start_val) * (i / steps), 2)
        if box:
            ratio = max(0.0, min(1.0, (val - s_min) / span))
            px = box["x"] + 8 + ratio * max(10.0, box["width"] - 16)
            py = box["y"] + box["height"] * 0.5
            page.mouse.move(px, py, steps=2)
        slider.evaluate(
            """(el, v) => {
                const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
                setter.call(el, String(v));
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            val,
        )
        time.sleep(duration_sec / steps)


def wait_until_beat_done(action_start_perf: float, beat_dur: float, pad: float = 0.35) -> None:
    elapsed = time.perf_counter() - action_start_perf
    rem = (beat_dur + pad) - elapsed
    if rem > 0.02:
        time.sleep(rem)


def ensure_clean_open_positions() -> None:
    try:
        data = json.loads(urllib.request.urlopen(f"{APP_URL}/api/trader/desk", timeout=15).read().decode())
        for pos in data.get("open_positions", []):
            req = urllib.request.Request(f"{APP_URL}/api/trader/positions/{pos['id']}", method="DELETE")
            urllib.request.urlopen(req, timeout=15).read()
    except Exception:
        pass


def main() -> None:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(RAW_VIDEO_DIR, ignore_errors=True)
    shutil.rmtree(AUDIO_TMP_DIR, ignore_errors=True)
    RAW_VIDEO_DIR.mkdir(parents=True, exist_ok=True)

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    ensure_clean_open_positions()

    print("1. Synthesizing per-beat narration audio...", flush=True)
    beat_files = synthesize_beats(BEATS, ffmpeg_exe)
    for k, (_, d) in beat_files.items():
        print(f"   {k}: {d:.2f}s", flush=True)

    beat_starts: dict[str, float] = {}
    raw_webm: Path | None = None
    trim_offset = 0.0
    total_timeline_dur = 0.0

    print("2. Recording live interactive walkthrough on Cloud Run...", flush=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            context = browser.new_context(
                viewport={"width": 1280, "height": 720},
                device_scale_factor=1,
                record_video_dir=str(RAW_VIDEO_DIR),
                record_video_size={"width": 1280, "height": 720},
            )
            context.add_init_script(CURSOR_INIT_JS)
            video_epoch = time.perf_counter()
            page = context.new_page()

            # Pre-load fully BEFORE marking t=0 so we trim any white/loading frames cleanly!
            page.goto(APP_URL, wait_until="networkidle", timeout=45000)
            page.get_by_text("Your Risk Management Rules").wait_for(timeout=25000)
            page.mouse.move(640, 140)
            time.sleep(0.8)
            page.screenshot(path=str(OUT_THUMB))

            demo_t0 = time.perf_counter()
            trim_offset = max(0.0, demo_t0 - video_epoch)
            print(f"   Page preloaded cleanly (trim_offset={trim_offset:.2f}s).", flush=True)

            def mark_beat(key: str) -> float:
                now_p = time.perf_counter()
                beat_starts[key] = now_p - demo_t0
                print(f"   -> {key} @ {beat_starts[key]:.2f}s", flush=True)
                return now_p

            # BEAT 1: Intro & Live Weekend Refresh
            t_b = mark_beat("beat01_intro")
            time.sleep(1.0)
            refresh_btn = page.locator("button:has-text('Refresh Live Now')")
            if refresh_btn.count() > 0 and refresh_btn.first.is_visible():
                move_and_click(page, refresh_btn, pause_before=0.35, pause_after=0.8)
            # Hover across the 4 KPI cards
            page.mouse.move(220, 210, steps=14)
            time.sleep(0.9)
            page.mouse.move(500, 210, steps=14)
            time.sleep(0.9)
            page.mouse.move(790, 210, steps=14)
            wait_until_beat_done(t_b, beat_files["beat01_intro"][1])

            # BEAT 2: Risk Management Rules
            t_b = mark_beat("beat02_risk_rules")
            page.evaluate("window.scrollTo({ top: 260, behavior: 'smooth' })")
            time.sleep(0.8)
            # Highlight Max Loss, Profit-Lock Arm, Pullback inputs, then click Save Risk Rules
            max_loss_in = page.locator("form input[type='number']").nth(1)
            move_and_click(page, max_loss_in, pause_before=0.25, pause_after=0.4)
            trail_arm_in = page.locator("form input[type='number']").nth(2)
            move_and_click(page, trail_arm_in, pause_before=0.25, pause_after=0.4)
            save_risk_btn = page.locator("button:has-text('Save Risk Rules')")
            move_and_click(page, save_risk_btn, pause_before=0.3, pause_after=0.8)
            wait_until_beat_done(t_b, beat_files["beat02_risk_rules"][1])

            # BEAT 3: Filter Buy Setups & Open Live Paper Position + Open What-If
            t_b = mark_beat("beat03_open_position")
            page.evaluate("window.scrollTo({ top: 760, behavior: 'smooth' })")
            time.sleep(0.7)
            buy_filter_btn = page.locator("button:has-text('Buy Setups')")
            if buy_filter_btn.count() > 0 and buy_filter_btn.first.is_visible():
                move_and_click(page, buy_filter_btn, pause_before=0.25, pause_after=0.7)
            track_btn = page.locator("button:has-text('Track / Buy @')").first
            move_and_click(page, track_btn, pause_before=0.35, pause_after=0.9)
            what_if_btn = page.get_by_role("button", name="Test What-If Price").first
            what_if_btn.wait_for(timeout=15000)
            page.evaluate("window.scrollTo({ top: 520, behavior: 'smooth' })")
            time.sleep(0.6)
            move_and_click(page, what_if_btn, pause_before=0.3, pause_after=0.6)
            slider = page.locator("input[type='range']").last
            slider.wait_for(timeout=10000)
            s_min = float(slider.get_attribute("min") or 100.0)
            entry_px = round(s_min / 0.88, 2)
            wait_until_beat_done(t_b, beat_files["beat03_open_position"][1])

            # BEAT 4: Rally +5.0% -> Trailing Profit-Lock Arms (Emerald Green)
            t_b = mark_beat("beat04_whatif_arm")
            peak_px = round(entry_px * 1.05, 1)
            animate_slider(page, slider, entry_px, peak_px, duration_sec=2.0, steps=22)
            wait_until_beat_done(t_b, beat_files["beat04_whatif_arm"][1])

            # BEAT 5: Pullback from Peak -> Amber SELL NOW Lock Profit
            t_b = mark_beat("beat05_whatif_pullback")
            pullback_px = round(entry_px * 1.028, 1)  # ~2.1% drop from 1.05 peak (>1.5% trigger)
            animate_slider(page, slider, peak_px, pullback_px, duration_sec=1.6, steps=18)
            wait_until_beat_done(t_b, beat_files["beat05_whatif_pullback"][1])

            # BEAT 6: Drop below -3% Stop-Loss -> Red SELL NOW Max Loss Limit Hit, then Remove
            t_b = mark_beat("beat06_whatif_stoploss")
            stop_px = round(max(s_min, entry_px * 0.958), 1)
            animate_slider(page, slider, pullback_px, stop_px, duration_sec=1.8, steps=20)
            time.sleep(2.4)
            remove_btn = page.get_by_role("button", name="Remove").first
            move_and_click(page, remove_btn, pause_before=0.3, pause_after=0.6)
            # Reset Buy Setups filter back to All (20)
            all_ideas_btn = page.locator("button:has-text('All (20)')")
            if all_ideas_btn.count() > 0 and all_ideas_btn.first.is_visible():
                all_ideas_btn.first.click()
            wait_until_beat_done(t_b, beat_files["beat06_whatif_stoploss"][1])

            # BEAT 7: Tab 2 — 20-Stock NSE Watchlist
            t_b = mark_beat("beat07_watchlist")
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            time.sleep(0.4)
            move_and_click(page, page.locator("button:has-text('2. Watchlist')"), pause_before=0.25, pause_after=0.7)
            page.get_by_text("RELIANCE").first.wait_for(timeout=15000)
            time.sleep(1.0)
            page.evaluate("window.scrollTo({ top: 420, behavior: 'smooth' })")
            time.sleep(1.8)
            page.mouse.move(1080, 440, steps=14)
            time.sleep(1.0)
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            wait_until_beat_done(t_b, beat_files["beat07_watchlist"][1])

            # BEAT 8: Tab 3 — Event Feed Filtering (M&A + Positive)
            t_b = mark_beat("beat08_events")
            move_and_click(page, page.locator("button:has-text('3. Event Feed')"), pause_before=0.25, pause_after=0.8)
            page.locator("text=AbnVol:").first.wait_for(timeout=15000)
            type_sel = page.locator("select").nth(1)
            dir_sel = page.locator("select").nth(2)
            move_and_click(page, type_sel, pause_before=0.2, pause_after=0.2)
            type_sel.select_option("m_and_a")
            time.sleep(0.8)
            dir_sel.select_option("positive")
            time.sleep(1.4)
            page.evaluate("window.scrollTo({ top: 260, behavior: 'smooth' })")
            wait_until_beat_done(t_b, beat_files["beat08_events"][1])

            # BEAT 9: Tab 4 — Event Study CAR Curve + Live Grounded Gemini Explanation
            t_b = mark_beat("beat09_study_explain")
            # Click first event card that has a real 2026/2025 D0 trading date (no missing_event_date!)
            valid_cards = page.locator("div.cursor-pointer:has-text('D0: 202')")
            target_card = valid_cards.first if valid_cards.count() > 0 else page.locator("text=AbnVol:").first
            move_and_click(page, target_card, pause_before=0.25, pause_after=0.6)
            page.get_by_text("Market-Model CAR Curve").wait_for(timeout=20000)
            page.evaluate("window.scrollTo({ top: 180, behavior: 'smooth' })")
            time.sleep(0.5)
            explain_btn = page.locator("button:has-text('Explain')").first
            if explain_btn.count() > 0 and explain_btn.is_visible():
                move_and_click(page, explain_btn, pause_before=0.2, pause_after=0.4)
                try:
                    page.locator("ul.list-disc li, div:has-text('Grounded Research Explanation') li").first.wait_for(timeout=14000)
                except Exception:
                    pass
            time.sleep(1.4)
            page.evaluate("window.scrollTo({ top: 430, behavior: 'smooth' })")
            wait_until_beat_done(t_b, beat_files["beat09_study_explain"][1])

            # BEAT 10: Tab 5 — Out-of-Sample Strategy Backtest & Indian Costs
            t_b = mark_beat("beat10_backtest")
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            time.sleep(0.4)
            move_and_click(page, page.locator("button:has-text('5. Strategy Backtest')"), pause_before=0.25, pause_after=0.6)
            page.get_by_text("Out-of-Sample").first.wait_for(timeout=25000)
            time.sleep(1.4)
            page.evaluate("window.scrollTo({ top: 380, behavior: 'smooth' })")
            time.sleep(2.2)
            page.mouse.move(960, 470, steps=14)
            wait_until_beat_done(t_b, beat_files["beat10_backtest"][1])

            # BEAT 11: Tab 6 — Risk Profile & Disclosures Outro
            t_b = mark_beat("beat11_outro")
            page.evaluate("window.scrollTo({ top: 0, behavior: 'smooth' })")
            time.sleep(0.4)
            move_and_click(page, page.locator("button:has-text('6. Risk Profile')"), pause_before=0.25, pause_after=0.6)
            page.get_by_text("Methodological Disclosures & Risk Profile").wait_for(timeout=10000)
            wait_until_beat_done(t_b, beat_files["beat11_outro"][1], pad=1.0)

            total_timeline_dur = time.perf_counter() - demo_t0
            video = page.video
            context.close()
            if video:
                raw_webm = Path(video.path())
            browser.close()
    finally:
        ensure_clean_open_positions()

    if not raw_webm or not raw_webm.exists():
        raise RuntimeError("Playwright failed to produce recorded video.")

    print("3. Building sample-accurate synced master narration track...", flush=True)
    master_wav = DEMO_DIR / "narration_synced.wav"
    build_synced_master_wav(beat_files, beat_starts, total_timeline_dur, master_wav)

    print("4. Encoding 720p H.264 MP4 + EBU R128 broadcast loudness-normalized stereo audio (-14 LUFS)...", flush=True)
    subprocess.run(
        [
            ffmpeg_exe,
            "-y",
            "-ss",
            f"{trim_offset:.3f}",
            "-i",
            str(raw_webm),
            "-i",
            str(master_wav),
            "-filter_complex",
            "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,aformat=sample_rates=44100:channel_layouts=stereo[aout]",
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(OUT_MP4),
        ],
        check=True,
    )

    shutil.rmtree(RAW_VIDEO_DIR, ignore_errors=True)
    shutil.rmtree(AUDIO_TMP_DIR, ignore_errors=True)
    master_wav.unlink(missing_ok=True)

    size_mb = OUT_MP4.stat().st_size / (1024 * 1024)
    print(f"SUCCESS: Saved {OUT_MP4} ({size_mb:.2f} MB, duration ~{total_timeline_dur:.1f}s)")


if __name__ == "__main__":
    main()
