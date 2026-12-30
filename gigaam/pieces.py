"""Cuts a recording into the pieces that the model takes, at its silences.

The model hears at most 25 s at once, so a longer recording is cut where the
voice detector finds no speech. All positions are samples at RATE.
"""

RATE = 16000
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
