"""Mouth movement from a recorded voice, and natural blink timing, as plain motion tracks.

The stages (a voice-band loudness envelope with a gate, a round/wide cue from band energy ratios,
and blink timing with an asymmetric close, hold and open) follow what LivLiv (Apache-2.0) does in
its speech and idle code; this is a small independent version for writing motion3 files offline.
It reads uncompressed WAV only and understands no words: the mouth follows loudness and a rough
vowel colour, which is lip flap, not true lip sync.
"""
import random
import wave


def _numpy():
    try:
        import numpy as np
    except ImportError:
        raise ValueError('Reading a voice recording needs NumPy in the plugin runtime') from None
    return np


def read_wav(path, limit_seconds=60):
    np = _numpy()
    with wave.open(str(path), 'rb') as handle:
        channels, width, rate, frames = handle.getnchannels(), handle.getsampwidth(), handle.getframerate(), handle.getnframes()
        if width not in (1, 2, 4) or handle.getcomptype() != 'NONE':
            raise ValueError('Give an uncompressed PCM WAV file (8, 16 or 32 bit)')
        if frames / rate > limit_seconds:
            raise ValueError('The recording is longer than %d seconds; cut it into shorter lines' % limit_seconds)
        raw = handle.readframes(frames)
    kind = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
    data = np.frombuffer(raw, kind).astype(np.float64)
    if width == 1:
        data -= 128
    data = data.reshape(-1, channels).mean(axis=1) / float(2 ** (8 * width - 1))
    return data, rate


def mouth_tracks(samples, rate, fps=30):
    """Returns {'seconds', 'open': [[t, 0..1]], 'form': [[t, -1..1]]}: open follows the voice's
    loudness; form is positive for wide vowels (ee) and negative for round ones (oo)."""
    np = _numpy()
    hop, size = max(1, int(rate * 0.010)), max(64, int(rate * 0.021))
    count = max(1, (len(samples) - size) // hop + 1)
    if len(samples) < size:
        samples = np.pad(samples, (0, size - len(samples)))
    window = np.blackman(size)
    frames = np.stack([samples[i * hop:i * hop + size] * window for i in range(count)])
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freq = np.fft.rfftfreq(size, 1.0 / rate)
    band = lambda lo, hi: power[:, (freq >= lo) & (freq < hi)].sum(axis=1) + 1e-12
    voice = np.sqrt(band(150, 1500))
    if voice.max() <= 1e-6:
        level = np.zeros(count)
    else:
        voiced = voice[voice > 0.05 * voice.max()]
        reference = np.percentile(voiced, 90)
        gate = 0.10 * reference
        level = np.clip((voice - gate) / max(1e-9, reference - gate), 0, 1) ** 0.75
    smooth = np.zeros(count)
    for i in range(1, count):  # fast to open, slower to close
        rise = level[i] > smooth[i - 1]
        smooth[i] = smooth[i - 1] + (0.6 if rise else 0.45) * (level[i] - smooth[i - 1])
    back = 10 * np.log10(band(300, 900) / band(1800, 3500))
    close = 10 * np.log10(band(250, 650) / band(650, 1300))
    loud = smooth > 0.3
    centre = float(np.clip(np.median(back[loud]) if loud.any() else 15.0, 8, 24))
    round_cue = np.clip((back - centre) / 10, 0, 1)
    wide_cue = np.clip((centre - back) / 3, 0, 1) * np.clip((close - 4) / 4, 0, 1)
    form = np.where(smooth > 0.15, wide_cue - round_cue, 0.0)
    kernel = np.ones(4) / 4
    form = np.convolve(form, kernel, mode='same')
    seconds = len(samples) / rate
    steps = int(seconds * fps) + 1
    at = np.clip(((np.arange(steps) / fps + 0.03) * rate / hop).astype(int), 0, count - 1)  # mouth leads the sound by 30 ms
    times = [round(i / fps, 4) for i in range(steps)]
    return {'seconds': seconds,
            'open': [[t, round(float(smooth[k]), 3)] for t, k in zip(times, at)],
            'form': [[t, round(float(form[k]), 3)] for t, k in zip(times, at)]}


def blink_times(seconds, seed=0, rate=1.0):
    """Times (seconds) at which natural blinks start: gaps of 1.8 to 5.6 s, with an occasional double blink."""
    rng = random.Random(seed)
    times, t = [], rng.uniform(0.8, 2.5)
    while t < seconds - 0.4:
        times.append(round(t, 3))
        if rng.random() < 0.18 and t + 0.31 < seconds - 0.4:
            times.append(round(t + 0.31, 3))
            t += 0.31
        t += (1.8 + rng.random() * 3.8) / max(0.2, rate)
    return times


def blink_value(t, starts, close=0.075, hold=0.035, opening=0.120):
    """Eye openness 1..0 at time t for blinks starting at `starts`: quick close, short hold, slower open."""
    value = 1.0
    for start in starts:
        u = t - start
        if 0 <= u < close:
            value = min(value, 1 - u / close)
        elif close <= u < close + hold:
            value = 0.0
        elif close + hold <= u < close + hold + opening:
            value = min(value, (u - close - hold) / opening)
    return value
