# Copyright (c) 2024 PaddlePaddle Authors. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""What happens to a page before and after PP-DocLayoutV4.

Changed from PaddleX 3.8.0 (inference/models/layout_analysis,
inference/pipelines/paddleocr_vl/utils.py and layout_parsing/utils.py):
only the path of this model with the settings of the PaddleOCR-VL 1.8
pipeline is kept; the geometry of the quads is done here instead of by
shapely; the grouping of blocks returns boxes and alignments instead of
pasted pictures; the resize is in resize.py instead of OpenCV.
"""

from collections import defaultdict

import numpy as np

from resize import bicubic

# The model's classes, in its order.
LABELS = (
    "abstract algorithm aside_text chart content display_formula doc_title figure_title footer "
    "footer_image footnote formula_number header header_image image inline_formula number "
    "paragraph_title reference reference_content seal table text vertical_text vision_footnote"
).split()
SIZE = 800
THRESHOLD = 0.3
# A box inside a box of these classes is dropped ("large" in the pipeline's
# layout_merge_bboxes_mode; all other classes are "union").
LARGE = [LABELS.index(name) for name in ("chart", "display_formula", "doc_title", "inline_formula", "paragraph_title")]
# Blocks that are never grouped.
ALONE = {"image", "header_image", "footer_image", "chart", "seal", "table"}


def model_inputs(rgb):
    """rgb: uint8, rows x columns x 3."""
    height, width = rgb.shape[:2]
    image = bicubic(rgb, SIZE, SIZE).astype(np.float32) * np.float32(1.0 / 255)
    return {
        "im_shape": np.array([[SIZE, SIZE]], np.float32),
        "image": np.ascontiguousarray(image.transpose(2, 0, 1)[None]),
        "scale_factor": np.array([[SIZE / height, SIZE / width]], np.float32),
    }


# ---- reading order, from the model's two matrices ----


def _find_cycle(n, edges):
    graph = defaultdict(list)
    for i, j in edges:
        graph[i].append(j)
    visited = [False] * n
    on_stack = [False] * n
    # Without recursion: a page can hold a chain of hundreds of boxes.
    for root in range(n):
        if visited[root]:
            continue
        visited[root] = on_stack[root] = True
        path = [root]
        todo = [iter(graph[root])]
        while todo:
            for neighbor in todo[-1]:
                if not visited[neighbor]:
                    visited[neighbor] = on_stack[neighbor] = True
                    path.append(neighbor)
                    todo.append(iter(graph[neighbor]))
                    break
                if on_stack[neighbor]:
                    return path[path.index(neighbor):]
            else:
                on_stack[path.pop()] = False
                todo.pop()
    return None


def _remove_cycles(n, edges):
    edges = dict(edges)
    while True:
        cycle = _find_cycle(n, edges)
        if cycle is None:
            return list(edges)
        weakest, lowest = None, 1e8
        for i, j in zip(cycle, cycle[1:] + cycle[:1]):
            if (i, j) in edges and edges[(i, j)] < lowest:
                weakest, lowest = (i, j), edges[(i, j)]
        del edges[weakest]


def _topological_sort(n, edges, scores):
    """Among the nodes without a predecessor, the one most before the others."""
    degree = [0] * n
    graph = defaultdict(list)
    for i, j in edges:
        graph[i].append(j)
        degree[j] += 1
    candidates = [i for i in range(n) if degree[i] == 0]
    result = []
    while candidates:
        best = candidates[0]
        if len(candidates) > 1:
            best, best_score = None, -1.0
            for c in candidates:
                score = sum(scores[c][o] for o in candidates if o != c)
                if score > best_score or (score == best_score and (best is None or c < best)):
                    best_score, best = score, c
        candidates.remove(best)
        result.append(best)
        for neighbor in graph[best]:
            degree[neighbor] -= 1
            if degree[neighbor] == 0:
                candidates.append(neighbor)
    return result


def _components(n, edges):
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in edges:
        a, b = find(i), find(j)
        if a != b:
            parent[a] = b
    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return list(groups.values())


def _order_of(roor, rel):
    """The rank of each element."""
    n = roor.shape[0]
    candidates = roor > 0
    np.fill_diagonal(candidates, False)
    edges = {(int(i), int(j)): float(roor[i, j]) for i, j in zip(*np.nonzero(candidates))}
    dag = _remove_cycles(n, edges)
    components = _components(n, dag)
    # A stable sigmoid: masked entries reach 1e4.
    scores = np.where(rel >= 0, 1.0 / (1.0 + np.exp(-np.abs(rel))), np.exp(-np.abs(rel)) / (1.0 + np.exp(-np.abs(rel))))
    np.fill_diagonal(scores, 0.0)
    votes = np.sum(scores, axis=0)

    sequences = []
    for component in components:
        nodes = sorted(component)
        if len(nodes) == 1:
            sequences.append(nodes)
            continue
        new = {old: i for i, old in enumerate(nodes)}
        local = [(new[u], new[v]) for u, v in dag if u in new and v in new]
        sequences.append([nodes[i] for i in _topological_sort(len(nodes), local, scores[np.ix_(nodes, nodes)])])

    means = sorted((np.mean([votes[node] for node in component]), i) for i, component in enumerate(components))
    position = np.zeros(n, np.int64)
    for rank, node in enumerate(node for _, i in means for node in sequences[i]):
        position[node] = rank
    return position


def reading_order(queries, rel_logits, roor_logits):
    """queries: the model's query of each box; one found under two labels has one rank."""
    if len(queries) <= 1:
        return np.zeros(len(queries), np.int64)
    unique, inverse = np.unique(queries, return_inverse=True)
    return _order_of(roor_logits[unique][:, unique], rel_logits[unique][:, unique])[inverse]


# ---- the geometry of the model's quads ----


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _area(points):
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def _crossing(a, b, c, d):
    """Where the segments ab and cd cross inside both, or None."""
    d1, d2 = _cross(c, d, a), _cross(c, d, b)
    d3, d4 = _cross(a, b, c), _cross(a, b, d)
    if d1 * d2 < 0 and d3 * d4 < 0:
        t = d1 / (d1 - d2)
        return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    return None


def _triangles(quad):
    """The quad as counter-clockwise triangles that do not overlap."""
    p = [(float(x), float(y)) for x, y in quad]
    parts = None
    for i in (0, 1):
        a, b, c, d = p[i], p[i + 1], p[i + 2], p[(i + 3) % 4]
        x = _crossing(a, b, c, d)
        if x:  # crossed edges: keep the larger of the two lobes
            parts = [max(([x, b, c], [x, d, a]), key=_area)]
            break
    if parts is None:
        # The diagonal from 0 lies inside when 1 and 3 are on different sides.
        if _cross(p[0], p[2], p[1]) * _cross(p[0], p[2], p[3]) <= 0:
            parts = [[p[0], p[1], p[2]], [p[0], p[2], p[3]]]
        else:
            parts = [[p[1], p[2], p[3]], [p[1], p[3], p[0]]]
    result = []
    for a, b, c in parts:
        turn = _cross(a, b, c)
        if turn:
            result.append([a, b, c] if turn > 0 else [a, c, b])
    return result


def _clip(subject, clip):
    """The part of a convex polygon inside a convex counter-clockwise one."""
    for a, b in zip(clip, clip[1:] + clip[:1]):
        if not subject:
            break
        kept = []
        previous = subject[-1]
        before = _cross(a, b, previous)
        for point in subject:
            side = _cross(a, b, point)
            if (side >= 0) != (before >= 0):
                t = before / (before - side)
                kept.append((previous[0] + t * (point[0] - previous[0]), previous[1] + t * (point[1] - previous[1])))
            if side >= 0:
                kept.append(point)
            previous, before = point, side
        subject = kept
    return subject


class Quad:
    def __init__(self, points):
        self.points = [(float(x), float(y)) for x, y in points]
        self.triangles = _triangles(self.points)
        self.area = sum(_area(t) for t in self.triangles)
        xs, ys = zip(*self.points)
        self.extent = (min(xs), min(ys), max(xs), max(ys))

    def intersection(self, other):
        a, b = self.extent, other.extent
        if a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]:
            return 0.0
        total = 0.0
        for first in self.triangles:
            for second in other.triangles:
                part = _clip(first, second)
                if len(part) > 2:
                    total += _area(part)
        return total


# ---- from the model's output to boxes ----


def detections(outputs, width, height):
    """The model's six outputs for one page -> blocks in reading order."""
    rows, counts, queries, rel_logits, roor_logits = outputs[:5]
    n = int(counts[0])
    rows, queries = rows[:n], queries[0, :n]
    # A row is label, score and four corners.
    quads = rows[:, 2:10]
    corners = quads.reshape(-1, 4, 2)
    boxes = np.column_stack([rows[:, :2], corners.min(axis=1), corners.max(axis=1)])
    boxes[:, 2:6] = np.round(boxes[:, 2:6]).astype(int)

    keep = np.flatnonzero((boxes[:, 1] > THRESHOLD) & (boxes[:, 0] > -1))
    if len(keep) == 0:
        return []
    boxes = boxes[keep]
    order = reading_order(queries[keep], rel_logits[0], roor_logits[0])
    shapes = [Quad(q) for q in corners[keep]]
    labels = boxes[:, 0].astype(int)

    # Non-maximum suppression, stricter within a class.
    left = np.argsort(boxes[:, 1])[::-1].tolist()
    selected = []
    while left:
        current = left.pop(0)
        selected.append(current)
        rest = []
        for i in left:
            inter = shapes[current].intersection(shapes[i])
            union = shapes[current].area + shapes[i].area - inter
            limit = 0.6 if labels[current] == labels[i] else 0.98
            if (inter / union if union > 0 else 0.0) < limit:
                rest.append(i)
        left = rest

    # A picture that is nearly the whole page goes, unless nothing else stays.
    if len(selected) > 1:
        limit = (0.82 if width > height else 0.93) * width * height
        large = [labels[i] == LABELS.index("image") and _area(shapes[i].points) > limit for i in selected]
        if not all(large):
            selected = [i for i, is_large in zip(selected, large) if not is_large]

    containers = [j for j in selected if labels[j] in LARGE]
    selected = [
        i for i in selected
        if not any(i != j and shapes[i].area > 0 and shapes[i].intersection(shapes[j]) / shapes[i].area >= 0.9
                   for j in containers)
    ]
    if not selected:
        return []
    selected = [selected[i] for i in np.argsort(order[selected].astype(np.float32))]

    blocks = []
    for i in selected:
        x0, y0, x1, y1 = boxes[i, 2:6]
        box = [int(max(0, x0)), int(max(0, y0)), int(min(width, x1)), int(min(height, y1))]
        if box[2] > box[0] and box[3] > box[1]:
            blocks.append({"label": LABELS[labels[i]], "box": box, "shape": shapes[i]})
    return drop_overlapped(blocks)


def drop_overlapped(blocks):
    """filter_boxes: of two boxes that mostly overlap, the smaller one goes."""
    blocks = [b for b in blocks if b["label"] != "reference"]
    areas = [_area(b["shape"].points) for b in blocks]
    dropped = set()
    for i, first in enumerate(blocks):
        x0, y0, x1, y1 = first["box"]
        if x1 - x0 < 6 or y1 - y0 < 6:
            dropped.add(i)
        for j in range(i + 1, len(blocks)):
            if i in dropped or j in dropped:
                continue
            second = blocks[j]
            smaller = min(first["shape"].area, second["shape"].area)
            ratio = first["shape"].intersection(second["shape"]) / smaller if smaller > 0 else 0.0
            labels = {first["label"], second["label"]}
            if "inline_formula" in labels and ratio > 0.5:
                dropped.update(k for k in (i, j) if blocks[k]["label"] == "inline_formula")
                continue
            if ratio > 0.7:
                # A picture and text over each other both stay.
                if labels & {"image", "table", "seal", "chart"} and len(labels) > 1:
                    if "table" not in labels or labels <= {"table", "image", "seal", "chart"}:
                        continue
                dropped.add(j if areas[i] >= areas[j] else i)
    return [b for i, b in enumerate(blocks) if i not in dropped]


# ---- from blocks to pieces ----


def _union_ratio(a, b):
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def _horizontal_ratio(a, b):
    overlap = min(a[2], b[2]) - max(a[0], b[0])
    if overlap <= 0:
        return 0
    span = max(a[2], b[2]) - min(a[0], b[0])
    return overlap / span if span > 0 else 0.0


def merge_blocks(blocks):
    """merge_blocks of paddleocr_vl: the pieces to read, in reading order.

    blocks: [{"label", "box"}]. A text that goes on in the next column or under
    a picture becomes one piece of several boxes.
    """
    def aligned(a, b):
        return abs(a - b) <= 5

    def covers_other(i, j):
        a, b = blocks[i]["box"], blocks[j]["box"]
        both = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
        return any(k not in (i, j) and other["label"] in ALONE and _union_ratio(both, other["box"]) > 0
                   for k, other in enumerate(blocks))

    text = [i for i, block in enumerate(blocks) if block["label"] not in ALONE]
    groups = []  # (indices, alignments)
    for previous, index in zip([None] + text, text):
        if previous is None:
            groups.append(([index], []))
            continue
        block, before = blocks[index]["box"], blocks[previous]["box"]
        both_text = blocks[index]["label"] == "text" and blocks[previous]["label"] == "text"
        overlap = _horizontal_ratio(block, before)
        next_column = (
            both_text and overlap == 0 and block[0] > before[2] and block[1] < before[3]
            and block[0] - before[2] < max(before[2] - before[0], block[2] - block[0]) * 0.3
        )
        around_picture = (
            both_text and overlap > 0 and block[3] >= before[1]
            and abs(block[1] - before[3]) < max(before[3] - before[1], block[3] - block[1]) * 0.5
            and (aligned(block[0], before[0]) ^ aligned(block[2], before[2]))
            and covers_other(index, previous)
        )
        if next_column or around_picture:
            if next_column:
                align = "center"
            else:
                align = "left" if aligned(block[0], before[0]) else "right"
            groups[-1][0].append(index)
            groups[-1][1].append(align)
        else:
            groups.append(([index], []))

    def piece(indices, aligns):
        return {"label": blocks[indices[0]]["label"], "boxes": [blocks[i]["box"] for i in indices], "aligns": aligns}

    starts = {indices[0]: (indices, aligns) for indices, aligns in groups}
    pieces = []
    i = 0
    while i < len(blocks):
        if i not in starts:  # a block that is never grouped
            pieces.append(piece([i], []))
            i += 1
            continue
        indices, aligns = starts[i]
        boxes = [blocks[k]["box"] for k in indices]
        width = max(b[2] - b[0] for b in boxes)
        if sum(b[3] - b[1] for b in boxes) / width >= 3:  # too tall as one picture
            pieces.extend(piece([k], []) for k in indices)
        else:
            pieces.append(piece(indices, aligns))
        # What lies between the members comes after the group.
        pieces.extend(piece([k], []) for k in range(i + 1, indices[-1]) if blocks[k]["label"] in ALONE)
        i = indices[-1] + 1
    return pieces


def pieces_of(outputs, width, height):
    blocks = detections(outputs, width, height)
    return merge_blocks([b for b in blocks if b["box"][2] - b["box"][0] > 2 and b["box"][3] - b["box"][1] > 2])
