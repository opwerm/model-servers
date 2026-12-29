"""Bicubic resize in numpy, with the numbers of OpenCV's INTER_CUBIC on x86.

There OpenCV hands 8 bit cubic resizing to Intel IPP, and the model's answers
were checked against that. This computes the same cubic (a = -0.75, edge pixels
repeated) in float32 and differs from it only in a rounding now and then, by one
step. It gives the same numbers on every processor, which OpenCV does not.
"""

import numpy as np


def _taps(source, target):
    """For each target position: four source positions and four weights."""
    f = (np.arange(target) + 0.5) * (source / target) - 0.5
    first = np.floor(f)
    x = f - first
    a = -0.75
    c0 = ((a * (x + 1) - 5 * a) * (x + 1) + 8 * a) * (x + 1) - 4 * a
    c1 = ((a + 2) * x - (a + 3)) * x * x + 1
    c2 = ((a + 2) * (1 - x) - (a + 3)) * (1 - x) * (1 - x) + 1
    weights = np.stack([c0, c1, c2, 1 - c0 - c1 - c2], axis=1).astype(np.float32)
    positions = first.astype(np.int64)[:, None] + np.arange(-1, 3)
    return np.clip(positions, 0, source - 1), weights


def bicubic(image, width, height):
    """image: uint8, rows x columns x 3."""
    rows, columns = image.shape[:2]
    if (columns, rows) == (width, height):
        return image
    xs, alpha = _taps(columns, width)
    ys, beta = _taps(rows, height)

    # Across. Only the pixels that are used are read, so the memory does not
    # grow with the picture.
    needed = ys.reshape(-1)[:, None]
    across = np.zeros((needed.size, width, 3), np.float32)
    for k in range(4):
        across += image[needed, xs[:, k]].astype(np.float32) * alpha[:, k][None, :, None]
    across = across.reshape(height, 4, width, 3)

    # Down.
    total = np.zeros((height, width, 3), np.float32)
    for k in range(4):
        total += across[:, k] * beta[:, k][:, None, None]
    return np.clip(np.rint(total), 0, 255).astype(np.uint8)
