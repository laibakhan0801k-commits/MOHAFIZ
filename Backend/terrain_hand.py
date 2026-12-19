# -*- coding: utf-8 -*-
"""
HAND terrain: Height Above Nearest Drainage.

Why this exists: the old model raised ONE flat water level across the whole
DEM. The DEM's lowest cells are where the Lai Nullah valley leaves the map
(south edge), so every scenario piled water into that corner and reported
10-30 m depths. HAND replaces absolute elevation with "how many metres above
the stream that drains this cell is this cell". A water STAGE h (metres above
the channel) then floods every cell with HAND <= h, and depth = h - HAND.
That is a standard flood-screening method (Nobre et al. 2011): water follows
the drainage network, the map edge is an open outlet, and depths stay
physically meaningful.

Steps: priority-flood depression filling (edges are outlets) -> D8 flow
direction -> flow accumulation -> channel = accumulation >= threshold ->
HAND = elevation - elevation of the channel cell the flow path reaches.
"""
import heapq
import numpy as np

# Upstream area that defines a channel cell. ~0.25 km2 at ~795 m2/cell.
CHANNEL_MIN_CELLS = 300

_NB = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def smooth(elev):
    """3x3 mean filter (NaN-aware, edge-replicating)."""
    H, W = elev.shape
    pad = np.pad(elev, 1, mode="edge")
    stack = np.stack([pad[1 + dr:1 + dr + H, 1 + dc:1 + dc + W]
                      for dr in (-1, 0, 1) for dc in (-1, 0, 1)])
    out = np.nanmean(stack, axis=0)
    return np.where(np.isnan(elev), np.nan, out)


def _fill_depressions(elev):
    H, W = elev.shape
    filled = elev.copy()
    seen = np.zeros((H, W), dtype=bool)
    heap = []
    for r in range(H):
        for c in range(W):
            if r in (0, H - 1) or c in (0, W - 1) or np.isnan(elev[r, c]):
                if not np.isnan(elev[r, c]):
                    heapq.heappush(heap, (elev[r, c], r, c))
                seen[r, c] = True
    eps = 1e-3
    while heap:
        z, r, c = heapq.heappop(heap)
        for dr, dc in _NB:
            nr, nc = r + dr, c + dc
            if 0 <= nr < H and 0 <= nc < W and not seen[nr, nc]:
                seen[nr, nc] = True
                nz = elev[nr, nc]
                if nz <= z:
                    nz = z + eps
                filled[nr, nc] = nz
                heapq.heappush(heap, (nz, nr, nc))
    return filled


def _flow_receivers(filled, cell_w_m, cell_h_m):
    """Steepest-descent D8 receiver index for every cell (-1 = leaves map)."""
    H, W = filled.shape
    best = np.full((H, W), -np.inf)
    recv = np.full((H, W), -1, dtype=np.int64)
    pad = np.pad(filled, 1, constant_values=np.nan)
    idx = np.arange(H * W).reshape(H, W)
    for dr, dc in _NB:
        nb = pad[1 + dr:1 + dr + H, 1 + dc:1 + dc + W]
        dist = np.hypot(dr * cell_h_m, dc * cell_w_m)
        slope = (filled - nb) / dist
        slope = np.where(np.isnan(nb), -np.inf, slope)
        better = slope > best
        nb_idx = np.pad(idx, 1, constant_values=-1)[1 + dr:1 + dr + H, 1 + dc:1 + dc + W]
        recv = np.where(better & (slope > 0), nb_idx, recv)
        best = np.where(better & (slope > 0), slope, best)
    return recv.ravel()


def compute_hand(elev, cell_w_m=25.7, cell_h_m=30.9, min_cells=CHANNEL_MIN_CELLS):
    """Returns (hand, channel_mask, flow_acc); NaN where elev is NaN."""
    H, W = elev.shape
    filled = _fill_depressions(elev)
    recv = _flow_receivers(filled, cell_w_m, cell_h_m)
    flat = filled.ravel()
    valid = ~np.isnan(flat)

    order = np.argsort(-np.where(valid, flat, -np.inf), kind="stable")  # high -> low
    acc = np.where(valid, 1.0, 0.0)
    for i in order:
        if not valid[i]:
            continue
        j = recv[i]
        if j >= 0:
            acc[j] += acc[i]
    channel = valid & (acc >= min_cells)

    ez = elev.ravel()
    chan_elev = np.full(H * W, np.nan)
    for i in order[::-1]:            # low -> high: receivers resolved first
        if not valid[i]:
            continue
        j = recv[i]
        if channel[i] or j < 0:
            chan_elev[i] = ez[i]
        else:
            chan_elev[i] = chan_elev[j]
    hand = np.where(valid, np.maximum(0.0, ez - chan_elev), np.nan)
    return hand.reshape(H, W), channel.reshape(H, W), acc.reshape(H, W)
