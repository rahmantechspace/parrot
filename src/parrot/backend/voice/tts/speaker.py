"""Parrot talks back: read answers aloud with an offline system voice or a cloud voice.

    speaker = Speaker(platform, router, settings)
    speaker.speak(text, on_level=beak, on_done=close_beak, beats=expressive_script)
    speaker.stop()

Text is split into chunks (or expressive "beats"); a worker synthesises them - offline voices through the
OS (Windows SAPI / macOS `say`), cloud voices through the AI router, several chunks in parallel - and a
player thread plays them through one shared output stream in 40 ms blocks. `on_level` receives the real
loudness of what is being heard (~25 times a second) so the parrot's beak moves with the voice.

`on_done` is called exactly once per `speak()` (also when interrupted), preceded by `on_level(0.0)`.
Callbacks run on background threads: marshal them to the UI thread.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from parrot import logs
from parrot.backend.ai import AIError
from parrot.backend.core import lang as _lang
from parrot.backend.voice.tts import expressive
from parrot.backend.voice.tts.audio_codec import Pipeline, chunk_text, decode_audio, resample
from parrot.backend.voice.tts.speech_text import BLOCK_S, SAMPLE_RATE, LevelMeter, Output, split_chunks, trim_silence

log = logging.getLogger(__name__)

_cloud_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="tts-cloud")


class _Job:
    def __init__(self, gen, text, on_level, on_done, engine, voice_id, beats):
        self.gen, self.text, self.on_level, self.on_done = gen, text, on_level, on_done
        self.engine, self.voice_id, self.beats = engine, voice_id, beats or None
        self.chunks: queue.Queue = queue.Queue()
        self.done_called = False
        self.t0 = time.perf_counter()
        self.session = logs.current_session()      # read aloud as part of the session that asked for it


class Speaker:
    def __init__(self, platform, router, settings, device=None):
        self.platform = platform
        self.router = router
        self.settings = settings
        self._out = Output(device)
        self._lock = threading.Lock()
        self._gen = 0
        self._jobs: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._player: threading.Thread | None = None
        self._voices = None
        self.last_engine: str | None = None
        self.last_latency_ms: int | None = None
        self.volume = 0.9
        self.on_problem: Callable[[str, str], None] | None = None     # (voice model, what went wrong)

    def _report(self, error: Exception) -> None:
        """Tell the user the cloud voice did not work, naming the voice model that was asked."""
        if self.on_problem is None:
            return
        try:
            route = self.router.describe("tts")
        except Exception:
            route = ""
        reason = str(error) if isinstance(error, AIError) else "The voice service could not be reached."
        try:
            self.on_problem(route or "the cloud voice", reason)
        except Exception:
            log.exception("reporting the voice problem failed")

    # ------------------------------------------------------------------ voices
    def system_voices(self):
        if self._voices is None:
            try:
                self._voices = self.platform.system_voices()
            except Exception:
                log.exception("listing system voices failed")
                self._voices = []
        return self._voices

    def _choose(self, text: str) -> tuple[str, str | None]:
        """-> (engine "system" | "cloud" | "none", system voice id)."""
        code = _lang.detect(text) or "en"
        preferred = self.settings.get("voice_engine") or "system"
        cloud_ok = self.router is not None and self.router.can("tts")
        if preferred == "cloud" and cloud_ok:
            return "cloud", None
        if not self.settings.get("offline_voice", True):          # built-in voice switched off: cloud or quiet
            if not cloud_ok:
                log.info("voice: no cloud voice and the built-in voice is off; not reading aloud")
            return ("cloud", None) if cloud_ok else ("none", None)
        voices = self.system_voices()
        wanted = self.settings.get("voice_name")
        chosen = next((v for v in voices if v.id == wanted or v.name == wanted), None) if wanted else None
        romanized = _lang.script_of(text) == "Latin"
        if chosen is not None and (chosen.language in ("", code) or (romanized and chosen.language == "en")):
            return "system", chosen.id
        same = [v for v in voices if v.language == code]
        if same:
            return "system", same[0].id
        if code != "en" and cloud_ok and self.settings.get("auto_voice_language", True):
            return "cloud", None
        if romanized or code == "en":
            en = [v for v in voices if v.language == "en"]
            return ("system", (chosen or (en[0] if en else voices[0])).id) if voices else (
                ("cloud", None) if cloud_ok else ("none", None))
        log.info("voice: no voice speaks %s; not reading aloud", _lang.name(code))
        return "none", None

    # ------------------------------------------------------------------ public
    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._worker is not None and self._worker.is_alive() and not self._jobs.empty() or \
                (self._player is not None and self._player.is_alive())

    def speak(self, text: str, on_level: Callable[[float], None] | None = None,
              on_done: Callable[[], None] | None = None, beats=None) -> None:
        text = (text or "").strip()
        engine, voice_id = self._choose(text) if text else ("none", None)
        self.last_engine = engine
        with self._lock:
            self._gen += 1
            job = _Job(self._gen, text if engine != "none" else "", on_level, on_done, engine, voice_id,
                       beats if engine != "none" else None)
            self._jobs.put(job)
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._work, name="parrot-tts", daemon=True)
                self._worker.start()

    def stop(self) -> None:
        with self._lock:
            self._gen += 1

    def warm_up(self) -> None:
        def run():
            try:
                self._out.acquire()
                self._out.release()
            except Exception as e:
                log.info("voice: warm-up could not open audio: %s", e)
        threading.Thread(target=run, name="parrot-tts-warm", daemon=True).start()

    def close(self) -> None:
        self.stop()
        self._out.close()

    def preview(self, voice_id: str | None, engine: str, text: str = "Hi! I'm Parrot. This is how I sound.") -> None:
        """Settings ▶ button: speak a sample with a specific voice."""
        with self._lock:
            self._gen += 1
            self._jobs.put(_Job(self._gen, text, None, None, engine, voice_id, None))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._work, name="parrot-tts", daemon=True)
                self._worker.start()

    # ------------------------------------------------------------------ internals
    def _stale(self, job) -> bool:
        return job.gen != self._gen

    def _finish(self, job) -> None:
        with self._lock:
            if job.done_called:
                return
            job.done_called = True
        for fn, args in ((job.on_level, (0.0,)), (job.on_done, ())):
            if fn:
                try:
                    fn(*args)
                except Exception:
                    log.exception("voice callback failed")

    def _work(self) -> None:
        while True:
            try:
                job = self._jobs.get(timeout=30)
            except queue.Empty:
                with self._lock:
                    if self._jobs.empty():
                        self._worker = None
                        return
                continue
            if self._stale(job) or not job.text:
                self._finish(job)
                continue
            try:
                with logs.session(job.session):
                    self._run(job)
            except Exception:
                log.exception("voice: speaking failed")
                job.chunks.put(None)
                self._finish(job)

    def _texts(self, job) -> list[str]:
        if job.beats:
            return [b.text for b in job.beats]
        return chunk_text(job.text) if job.engine == "cloud" else split_chunks(job.text)

    def _synth_system(self, text: str, voice_id: str | None) -> np.ndarray:
        pcm, rate = self.platform.synthesize(text, voice_id, 1.0)
        return resample(np.asarray(pcm, dtype=np.int16), rate, SAMPLE_RATE)

    def _synth_cloud(self, text: str) -> np.ndarray:
        audio, mime = self.router.speak(text, voice=self.settings.get("cloud_voice") or None)
        pcm, rate = decode_audio(audio, mime)
        return resample(pcm, rate, SAMPLE_RATE)

    def _audio(self, job):
        """Yield (index, count, pcm) for the job. A cloud voice that fails is not replaced by another voice:
        reading stops and the user is told which voice model has the problem."""
        texts = self._texts(job)
        done = 0
        if job.engine == "cloud":
            pipe = Pipeline(self._synth_cloud, texts, _cloud_pool, lookahead=3)
            try:
                while done < len(texts):
                    pcm = pipe.get(done, cancelled=lambda: self._stale(job))
                    if pcm is None:
                        return
                    yield done, len(texts), pcm
                    done += 1
            except Exception as e:
                log.warning("voice: cloud voice failed (%s); not reading aloud", e)
                self._report(e)
            finally:
                pipe.cancel()
            return
        for i in range(done, len(texts)):
            if self._stale(job):
                return
            yield i, len(texts), self._synth_system(texts[i], job.voice_id)

    def _run(self, job) -> None:
        player = None
        for n, count, pcm in self._audio(job):
            if self._stale(job):
                break
            beat = job.beats[n] if job.beats and n < len(job.beats) else None
            if beat is not None:
                pcm = trim_silence(pcm, lead_s=0.02, tail_s=0.05)
                pcm = expressive.stretch(pcm, beat.pace, SAMPLE_RATE)
                if beat.pause_ms:
                    pcm = np.concatenate([pcm, expressive.silence(beat.pause_ms, SAMPLE_RATE)])
            else:
                pcm = trim_silence(pcm, lead_s=0.02 if player is None else None,
                                   tail_s=0.08 if n == count - 1 else 0.3)
            if player is None:
                previous = self._player
                if previous is not None and previous.is_alive():
                    previous.join(0.3)            # let interrupted speech release the device
                player = threading.Thread(target=logs.carry(self._play), args=(job,), name="parrot-tts-play", daemon=True)
                self._player = player
                player.start()
            job.chunks.put(pcm)
        job.chunks.put(None)
        if player is None:
            self._finish(job)

    def _play(self, job) -> None:
        try:
            stream = self._out.acquire()
        except Exception as e:
            log.warning("voice: no audio output (%s)", e)
            self._finish(job)
            return
        block = int(SAMPLE_RATE * BLOCK_S)
        delay = max(0, min(8, round(float(getattr(stream, "latency", 0.1)) / BLOCK_S)))
        meter, pending = LevelMeter(), []
        first, broken = True, False
        try:
            with self._out.lock:
                while not self._stale(job):
                    pcm = job.chunks.get()
                    if pcm is None:
                        break
                    for i in range(0, pcm.size, block):
                        if self._stale(job):
                            break
                        part = pcm[i:i + block]
                        pending.append(meter(part))
                        if self.volume < 0.999:
                            part = (part.astype(np.float32) * self.volume).astype(np.int16)
                        stream.write(part)
                        if first:
                            self.last_latency_ms = int((time.perf_counter() - job.t0) * 1000)
                            first = False
                        if len(pending) > delay:
                            self._level(job, pending.pop(0))
                for lvl in pending:
                    if self._stale(job):
                        break
                    self._level(job, lvl)
                    time.sleep(BLOCK_S)
        except Exception as e:
            log.info("voice: playback failed: %s", e)
            broken = True
        finally:
            self._out.release(broken)
            self._finish(job)

    @staticmethod
    def _level(job, level) -> None:
        if job.on_level:
            try:
                job.on_level(level)
            except Exception:
                log.exception("voice on_level failed")
