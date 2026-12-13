import asyncio
import json
import os
import re
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional


VOICES = {
    "Sreymom (ស្រីមុំ - Female)": "km-KH-SreymomNeural",
    "Piseth (ពិសិដ្ឋ - Male)": "km-KH-PisethNeural",
}


@dataclass
class SrtCue:
    index: int
    start_ms: int
    end_ms: int
    text: str
    voice: str = "km-KH-SreymomNeural"
    audio_path: Optional[str] = None
    actual_ms: int = 0
    status: str = "pending"  # pending | synthesizing | done | error | skipped

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)


def _ts_to_ms(ts: str) -> int:
    m = re.match(r"(\d+):(\d+):(\d+)[,.](\d+)", ts.strip())
    if not m:
        return 0
    h, mn, s, ms = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4).ljust(3, "0")[:3])
    return ((h * 3600) + (mn * 60) + s) * 1000 + ms


def ms_to_ts(ms: int) -> str:
    ms = max(0, int(ms))
    s, rem_ms = divmod(ms, 1000)
    mn, rem_s = divmod(s, 60)
    h, rem_mn = divmod(mn, 60)
    return f"{h:02d}:{rem_mn:02d}:{rem_s:02d}.{rem_ms:03d}"


def parse_srt(srt_path: str, default_voice: str = "km-KH-SreymomNeural") -> List[SrtCue]:
    with open(srt_path, "r", encoding="utf-8-sig") as f:
        raw = f.read()
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    cues: List[SrtCue] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        ts_idx = 1 if "-->" in lines[1] else 0
        if "-->" not in lines[ts_idx]:
            continue
        parts = lines[ts_idx].split("-->")
        start_ms = _ts_to_ms(parts[0])
        end_ms = _ts_to_ms(parts[1])
        text = " ".join(lines[ts_idx + 1 :]).strip()
        cue_voice = default_voice
        m_tag = re.match(r"^(?:\[(M|F|Male|Female|Piseth|Sreymom|ប្រុស|ស្រី)\]|(M|F|Male|Female|Piseth|Sreymom|ប្រុស|ស្រី)\s*:)\s*(.+)$", text, re.IGNORECASE)
        if m_tag:
            tag = (m_tag.group(1) or m_tag.group(2) or "").lower()
            text = m_tag.group(3).strip()
            if tag in ("m", "male", "piseth", "ប្រុស"):
                cue_voice = "km-KH-PisethNeural"
            elif tag in ("f", "female", "sreymom", "ស្រី"):
                cue_voice = "km-KH-SreymomNeural"
        idx = int(lines[0]) if ts_idx == 1 and lines[0].isdigit() else len(cues) + 1
        cues.append(SrtCue(index=idx, start_ms=start_ms, end_ms=end_ms, text=text, voice=cue_voice))
    return cues


def has_speakable_text(text: str) -> bool:
    return bool(re.search(r"[\u1780-\u17D3\u17E0-\u17E9a-zA-Z0-9\u4e00-\u9fff]", text or ""))


def normalize_khmer_tts(text: str) -> str:
    t = re.sub(r"<[^>]+>", " ", text or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def get_audio_duration_ms(path: str) -> int:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return int(float(out) * 1000)
    except Exception:
        return 0


async def _synth_single_cue(
    sem: asyncio.Semaphore,
    cue: SrtCue,
    out_mp3: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    timeout_s: float = 22.0,
) -> bool:
    import edge_tts

    norm = normalize_khmer_tts(cue.text)
    if not has_speakable_text(norm):
        return False

    clean = re.sub(r"[!！?？។៖ៗ«»\"'()\[\]—–\-]+", " ", norm)
    clean = re.sub(r"\s+", " ", clean).strip()
    variants = [norm]
    if clean and clean != norm:
        variants.append(clean)

    async with sem:
        for delay in (0.3, 0.8):
            for txt in variants[:2]:
                try:
                    comm = edge_tts.Communicate(text=txt, voice=cue.voice, rate=rate, pitch=pitch)
                    await asyncio.wait_for(comm.save(out_mp3), timeout=timeout_s)
                    if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 128:
                        return True
                except Exception:
                    await asyncio.sleep(delay)
    return False


async def synthesize_all_cues(
    cues: List[SrtCue],
    cues_dir: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    concurrency: int = 4,
    progress_cb: Optional[Callable[[int, int, SrtCue], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> None:
    os.makedirs(cues_dir, exist_ok=True)
    sem = asyncio.Semaphore(max(1, concurrency))
    total = len(cues)
    done_count = 0

    async def _run_one(cue: SrtCue):
        nonlocal done_count
        if cancel_check and cancel_check():
            return
        cue.status = "synthesizing"
        out_mp3 = os.path.join(cues_dir, f"cue_{cue.index:04d}.mp3")
        ok = await _synth_single_cue(sem, cue, out_mp3, rate=rate, pitch=pitch)
        if ok:
            cue.audio_path = out_mp3
            cue.actual_ms = get_audio_duration_ms(out_mp3)
            cue.status = "done"
        else:
            cue.status = "skipped" if not has_speakable_text(cue.text) else "error"
        done_count += 1
        if progress_cb:
            progress_cb(done_count, total, cue)

    await asyncio.gather(*[_run_one(c) for c in cues])


def build_timeline_audio(
    cues: List[SrtCue],
    output_path: str,
    auto_fit_speed: bool = True,
    max_atempo: float = 1.85,
) -> str:
    valid_cues = [c for c in cues if c.audio_path and os.path.exists(c.audio_path)]
    if not valid_cues:
        raise ValueError("មិនមានឯកសារសំឡេងណាមួយត្រូវបានបង្កើតទេ។")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"

    inputs: List[str] = []
    filter_parts: List[str] = []
    mix_labels: List[str] = []
    cursor_ms = 0

    for idx, cue in enumerate(valid_cues):
        inputs.extend(["-i", cue.audio_path])
        chain = f"[{idx}:a]"

        if auto_fit_speed:
            # Available window before next cue starts (prevent overlapping voices!)
            if idx + 1 < len(valid_cues):
                next_start = valid_cues[idx + 1].start_ms
                max_slot_ms = max(250, next_start - cue.start_ms - 35)
            else:
                max_slot_ms = max(250, cue.duration_ms)

            target_ms = min(cue.duration_ms, max_slot_ms) if cue.duration_ms > 250 else max_slot_ms

            if cue.actual_ms > 0 and target_ms > 200:
                if cue.actual_ms > target_ms:
                    ratio = min(max_atempo, cue.actual_ms / max(1, target_ms))
                    if ratio > 1.02:
                        if ratio <= 2.0:
                            chain += f"atempo={ratio:.3f},"
                        else:
                            chain += f"atempo=2.0,atempo={ratio / 2.0:.3f},"

            delay_ms = max(0, cue.start_ms)
        else:
            # Natural speed, NO overlap: push start if previous cue is still speaking
            delay_ms = max(cue.start_ms, cursor_ms)
            cursor_ms = delay_ms + max(200, cue.actual_ms) + 40

        chain += f"adelay={delay_ms}|{delay_ms}[a{idx}]"
        filter_parts.append(chain)
        mix_labels.append(f"[a{idx}]")

    mix_in = "".join(mix_labels)
    filter_parts.append(f"{mix_in}amix=inputs={len(valid_cues)}:duration=longest:dropout_transition=0:normalize=0[out]")
    filter_complex = ";".join(filter_parts)

    ext = os.path.splitext(output_path)[1].lower()
    codec_args = ["-c:a", "libmp3lame", "-b:a", "192k"] if ext == ".mp3" else ["-c:a", "pcm_s16le"]

    cmd = [
        ffmpeg_bin,
        "-y",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
        *codec_args,
        output_path,
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg error: {proc.stderr[-500:]}")
    return output_path


def _extract_json_array(raw: str) -> list:
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if not m:
        raise ValueError("AI មិនបានត្រឡប់ JSON ត្រឹមត្រូវទេ។")
    return json.loads(m.group(0))


def ai_prepare_cues(
    cues: List[SrtCue],
    provider: str,
    api_key: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> None:
    """Use Gemini or Claude API to naturalize Khmer spoken dialogue and detect Male/Female voice."""
    if not api_key.strip():
        raise ValueError("សូមបញ្ចូល API Key ជាមុនសិន។")

    batch_size = 25
    total = len(cues)
    for start in range(0, total, batch_size):
        batch = cues[start : start + batch_size]
        payload_items = [{"index": c.index, "text": c.text} for c in batch]
        prompt = (
            "You are a Khmer drama dubbing script editor. For each subtitle line below:\n"
            "Rewrite 'text' into natural, concise spoken Khmer suitable for fast-paced voice acting (keep original meaning and timing).\n"
            "Return ONLY a valid JSON array of objects: [{\"index\": 1, \"text\": \"...\"}].\n\n"
            + json.dumps(payload_items, ensure_ascii=False)
        )

        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key.strip()}"
            body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        elif provider == "claude":
            url = "https://api.anthropic.com/v1/messages"
            body = json.dumps({
                "model": "claude-3-5-haiku-latest",
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "x-api-key": api_key.strip(),
                    "anthropic-version": "2023-06-01",
                },
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_text = data["content"][0]["text"]
        else:
            raise ValueError(f"Unknown AI provider: {provider}")

        items = _extract_json_array(raw_text)
        by_idx = {int(it["index"]): it for it in items if "index" in it}
        for c in batch:
            it = by_idx.get(c.index)
            if it:
                if it.get("text"):
                    c.text = str(it["text"]).strip()
                g = str(it.get("gender", "")).upper()
                if g == "M":
                    c.voice = "km-KH-PisethNeural"
                elif g == "F":
                    c.voice = "km-KH-SreymomNeural"

        if progress_cb:
            progress_cb(min(start + batch_size, total), total)


def local_prepare_cues(
    cues: List[SrtCue],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> None:
    """Offline/Free Khmer text cleanup & pronoun-based Male/Female voice detection."""
    male_hints = ("បាទ", "លោក", "បុរស", "ប្រុស", "កំលោះ", "ប៉ា", "ពូ", "តា")
    female_hints = ("ចាស", "ចា៎", "នាង", "ស្រី", "ក្រមុំ", "ម៉ាក់", "មីង", "យាយ")
    total = len(cues)
    for i, c in enumerate(cues):
        txt = normalize_khmer_tts(c.text)
        # Clean excessive symbols for smoother TTS reading
        txt = re.sub(r"[«»\"'\(\)\[\]]+", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        c.text = txt

        m_score = sum(1 for w in male_hints if w in txt)
        f_score = sum(1 for w in female_hints if w in txt)
        if m_score > f_score:
            c.voice = "km-KH-PisethNeural"
        elif f_score > m_score:
            c.voice = "km-KH-SreymomNeural"
        # If tied/neutral, alternate or keep existing
        if progress_cb:
            progress_cb(i + 1, total)
