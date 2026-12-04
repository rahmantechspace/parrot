"""The microphone recorder."""


def test_a_microphone_that_never_stops_does_not_freeze_the_session(monkeypatch):
    """Seen live on 5 Dec: the system's "stop" for the microphone never returned, on the thread that handles
    the shortcut, so nothing was typed and every further press waited behind it."""
    import threading
    import time

    import numpy as np

    from parrot.backend.voice.stt import audio
    monkeypatch.setattr(audio, "CLOSE_WAIT_S", 0.1)
    release = threading.Event()

    class Stuck:
        closed = False

        def stop(self):
            release.wait(5)

        def close(self):
            self.closed = True
    rec = audio.Recorder()
    stream = Stuck()
    rec._stream = stream
    rec._chunks = [np.ones(800, dtype=np.int16)]
    t0 = time.time()
    samples = rec.stop()
    assert time.time() - t0 < 1.0 and samples.size == 800 and not rec.active      # the session goes on
    release.set()                                                                 # the device answers after all
    for _ in range(50):
        if stream.closed:
            break
        time.sleep(0.02)
    assert stream.closed                                                          # and the stream is closed then
