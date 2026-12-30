"""Cuts a recording into the pieces that the model takes, at its silences.

The model hears at most 25 s at once, so a longer recording is cut where the
voice detector finds no speech. For some pieces of speech the model gives no
text or too little of it, while their halves give all words: such a piece is
read again in parts. All positions are samples at RATE.
"""

import array
import math

RATE = 16000
# A reading with fewer characters than this for each second is not trusted,
# if the piece is longer than SHORTEST_CUT.
SPARSE = 3
SHORTEST_CUT = 4 * RATE
# Below the 25 s window of the engine.
MAX_PIECE = 24 * RATE
# Speech this close together is one piece, while it fits.
JOIN_GAP = 1 * RATE
# The detector gets this much at a time, to bound the memory of a long
# recording. Speech that ends in the last MARGIN of a block is looked at again
# at the start of the next one.
BLOCK = 600 * RATE
MARGIN = 30 * RATE


def speech(total, read, detect, block=BLOCK, margin=MARGIN):
    """The stretches of speech, in order, as (start, end).

    read(start, count) gives the samples; detect(samples) gives the stretches
    in them, counted from their first one."""
    at = 0
    while at < total:
        count = min(block, total - at)
        found = detect(read(at, count))
        if at + count >= total:
            for start, end in found:
                yield at + start, at + end
            return
        edge = count - margin
        done = 0
        for start, end in found:
            # A stretch at the very start would never get past the edge.
            if end > edge and start > 0:
                at += start
                break
            yield at + start, at + end
            done = end
        else:
            at += max(done, edge)


def quietest(samples):
    """Where to cut `samples` (f32le, as all processors here keep numbers) in
    two: the middle of the quietest 100 ms of its middle third."""
    values = array.array("f", samples)
    step = RATE // 100
    low, high = len(values) // 3, 2 * len(values) // 3
    energy = [math.sumprod(values[i:i + step], values[i:i + step]) for i in range(low, high - step + 1, step)]
    best = min(range(len(energy) - 9), key=lambda i: sum(energy[i:i + 10]))
    return low + (best + 5) * step


def listen(start, end, read, hear):
    """What hear(samples) makes of [start, end): the (start, end, text) read,
    and the (start, end) that stayed empty at every size."""
    samples = read(start, end - start)
    text = hear(samples)
    found = [(start, end, text)] if text else []
    if end - start > SHORTEST_CUT and len(text) < SPARSE * (end - start) / RATE:
        middle = start + quietest(samples)
        first, lost_first = listen(start, middle, read, hear)
        second, lost_second = listen(middle, end, read, hear)
        halves = first + second
        if len(" ".join(t for _, _, t in halves)) > len(text):
            return halves, lost_first + lost_second
    return found, [] if text else [(start, end)]


def pack(spans, longest=MAX_PIECE, gap=JOIN_GAP):
    """Joins stretches that are close, and cuts one that is longer than
    `longest` (the detector cuts those itself, at its longest pause)."""
    piece = None
    for start, end in spans:
        while end - start > longest:
            if piece:
                yield piece
                piece = None
            yield start, start + longest
            start += longest
        if piece and start - piece[1] <= gap and end - piece[0] <= longest:
            piece = piece[0], end
        else:
            if piece:
                yield piece
            piece = start, end
    if piece:
        yield piece
