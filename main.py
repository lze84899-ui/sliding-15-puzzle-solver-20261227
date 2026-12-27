import os
import sys
import base64
import lzma
import itertools

# Sliding 15-puzzle optimal solver.
# Heuristic: max over three disjoint additive pattern-database partitions
# (5+5+5 tiles).  For each group the table stores, for every placement of
# its five tiles plus the blank, (pattern distance - Manhattan distance
# of the group) / 2, which is a small non-negative integer.  Hence a
# partition heuristic is  Manhattan(total) + 2 * sum of table values.
# Tables are kept in table.txt: one base64 line per group, lzma-compressed
# nibble-packed values in a fixed cell order.  Search is IDA* (iterative
# deepening A*) with the admissible heuristic above, so the first solution
# found at the final bound is provably optimal; only its length is output.

PARTITIONS = (
    ((1, 2, 3, 5, 6), (4, 7, 8, 11, 12), (9, 10, 13, 14, 15)),
    ((1, 5, 9, 2, 6), (13, 10, 14, 11, 15), (3, 7, 4, 8, 12)),
    ((9, 5, 10, 13, 1), (7, 6, 3, 4, 8), (11, 15, 12, 14, 2)),
)
# Cell order used when the tables were written (a Hilbert-like order,
# which makes the compressed tables smaller).
ORDER = (0, 4, 5, 1, 2, 3, 7, 6, 10, 11, 15, 14, 13, 12, 8, 9)
RANK = [0] * 16
for _i, _c in enumerate(ORDER):
    RANK[_c] = _i

ADJ = []
for _i in range(16):
    _r, _c = divmod(_i, 4)
    _a = []
    if _r > 0:
        _a.append(_i - 4)
    if _r < 3:
        _a.append(_i + 4)
    if _c > 0:
        _a.append(_i - 1)
    if _c < 3:
        _a.append(_i + 1)
    ADJ.append(tuple(_a))

# Manhattan distance of tile t at cell p, and its change on a move.
MD = [[0] * 16 for _ in range(16)]
for _t in range(1, 16):
    for _p in range(16):
        MD[_t][_p] = abs((_t - 1) // 4 - _p // 4) + abs((_t - 1) % 4 - _p % 4)
DMD = [0] * (16 * 256)
for _t in range(1, 16):
    for _bl in range(16):
        for _nb in range(16):
            DMD[(_t << 8) | (_bl << 4) | _nb] = MD[_t][_bl] - MD[_t][_nb]


def load_tables():
    """Return, per partition, per tile, lookup info for the search.

    Each group table is expanded into a list `blocks` indexed by the
    packed positions of tiles g[4],g[3],g[2],g[1]; each block is 256
    bytes indexed by (rank[pos of g[0]] << 4) | rank[blank].
    """
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "table.txt"), "rb") as fh:
        lines = fh.read().split()
    hi_table = bytes(i >> 4 for i in range(256))
    lo_table = bytes(i & 15 for i in range(256))
    # Templates for expanding a 132-value segment into a 256-byte block,
    # cached by the mask of the four high tiles' cells.
    templates = {}
    for combo in itertools.combinations(ORDER, 4):
        mask = 0
        for cell in combo:
            mask |= 1 << cell
        arr = bytearray(256)
        k = 0
        for p0 in ORDER:
            if mask >> p0 & 1:
                continue
            for bl in ORDER:
                if bl == p0 or (mask >> bl & 1):
                    continue
                arr[(RANK[p0] << 4) | RANK[bl]] = k
                k += 1
        templates[mask] = bytes(arr)

    perms = list(itertools.permutations(ORDER, 4))
    indices = [(a << 12) | (b << 8) | (c << 4) | d for a, b, c, d in perms]
    tmpls = [templates[(1 << a) | (1 << b) | (1 << c) | (1 << d)]
             for a, b, c, d in perms]
    pad = bytes(124)

    infos = []
    line_no = 0
    for partition in PARTITIONS:
        info = [None] * 16
        for gi, group in enumerate(partition):
            packed = lzma.decompress(base64.b64decode(lines[line_no]))
            line_no += 1
            seq = bytearray(5765760)
            seq[0::2] = packed.translate(hi_table)
            seq[1::2] = packed.translate(lo_table)
            seq = bytes(seq)
            blocks = [None] * 65536
            segs = [seq[i:i + 132] for i in range(0, len(seq), 132)]
            for idx, tmpl, seg in zip(indices, tmpls, segs):
                blocks[idx] = tmpl.translate(seg + pad)
            for si, tile in enumerate(group):
                # si == 0: tile is g[0], its position is in the low byte.
                # si >= 1: tile position is a nibble of the high index,
                # shift = 4 * (si - 1)  (g[1] -> 0, g[2] -> 4, ...).
                info[tile] = (blocks, si, 4 * (si - 1) if si else 0, gi)
        infos.append(info)
    return infos


INFOS = load_tables()
I0, I1, I2 = INFOS
FLAT = [None] * 16
for _t in range(1, 16):
    FLAT[_t] = I0[_t] + I1[_t] + I2[_t]


def solve(board_in):
    board = board_in[:]
    pos = [0] * 16
    for i, t in enumerate(board):
        pos[t] = i
    blank = pos[0]
    # Per group: high index, rank of g[0] position shifted, table value.
    high = [0] * 9
    low0 = [0] * 9
    resid = [0] * 9
    hs = [0] * 3
    md = 0
    for t in range(1, 16):
        md += MD[t][pos[t]]
    for p in range(3):
        total = 0
        for gi, group in enumerate(PARTITIONS[p]):
            slot = p * 3 + gi
            hidx = (pos[group[4]] << 12) | (pos[group[3]] << 8) | \
                   (pos[group[2]] << 4) | pos[group[1]]
            high[slot] = hidx
            low0[slot] = RANK[pos[group[0]]] << 4
            blocks = INFOS[p][group[0]][0]
            r = blocks[hidx][low0[slot] | RANK[blank]]
            resid[slot] = r
            total += r
        hs[p] = md + 2 * total
    bound = max(hs)
    if bound == 0:
        return 0
    adj = ADJ
    dmd_table = DMD
    rank = RANK
    flat = FLAT

    def dfs(blank, g, prev, h0, h1, h2):
        best = 10 ** 9
        ng = g + 1
        lim = bound - ng
        rblank4 = rank[blank] << 4
        for nb in adj[blank]:
            if nb == prev:
                continue
            tile = board[nb]
            dmd = dmd_table[(tile << 8) | (blank << 4) | nb]
            delta = blank - nb
            rnb = rank[nb]
            # Partition 0: only the group containing `tile` can change
            # its table value (blank moves are zero-cost for other
            # groups in an additive pattern database).
            (blocks0, si0, sh0, gi, blocks1, si1, sh1, gi1,
             blocks2, si2, sh2, gi2) = flat[tile]
            gi1 += 3
            gi2 += 6
            oh0 = high[gi]
            if si0 == 0:
                nh_idx0 = oh0
                r0 = blocks0[oh0][rblank4 | rnb]
            else:
                nh_idx0 = oh0 + (delta << sh0)
                r0 = blocks0[nh_idx0][low0[gi] | rnb]
            or0 = resid[gi]
            nh0 = h0 + dmd + 2 * (r0 - or0)
            if nh0 > lim:
                f = ng + nh0
                if f < best:
                    best = f
                continue
            oh1 = high[gi1]
            if si1 == 0:
                nh_idx1 = oh1
                r1 = blocks1[oh1][rblank4 | rnb]
            else:
                nh_idx1 = oh1 + (delta << sh1)
                r1 = blocks1[nh_idx1][low0[gi1] | rnb]
            or1 = resid[gi1]
            nh1 = h1 + dmd + 2 * (r1 - or1)
            if nh1 > lim:
                f = ng + nh1
                if f < best:
                    best = f
                continue
            oh2 = high[gi2]
            if si2 == 0:
                nh_idx2 = oh2
                r2 = blocks2[oh2][rblank4 | rnb]
            else:
                nh_idx2 = oh2 + (delta << sh2)
                r2 = blocks2[nh_idx2][low0[gi2] | rnb]
            or2 = resid[gi2]
            nh2 = h2 + dmd + 2 * (r2 - or2)
            if nh2 > lim:
                f = ng + nh2
                if f < best:
                    best = f
                continue
            nh = nh0
            if nh1 > nh:
                nh = nh1
            if nh2 > nh:
                nh = nh2
            if nh == 0:
                return -ng
            # Apply move, recurse, undo.  low0 changes only when the
            # moved tile is g[0] of its group.
            ol0 = low0[gi]
            ol1 = low0[gi1]
            ol2 = low0[gi2]
            high[gi] = nh_idx0
            resid[gi] = r0
            if si0 == 0:
                low0[gi] = rblank4
            high[gi1] = nh_idx1
            resid[gi1] = r1
            if si1 == 0:
                low0[gi1] = rblank4
            high[gi2] = nh_idx2
            resid[gi2] = r2
            if si2 == 0:
                low0[gi2] = rblank4
            board[blank] = tile
            board[nb] = 0
            res = dfs(nb, ng, blank, nh0, nh1, nh2)
            board[nb] = tile
            board[blank] = 0
            high[gi] = oh0
            low0[gi] = ol0
            resid[gi] = or0
            high[gi1] = oh1
            low0[gi1] = ol1
            resid[gi1] = or1
            high[gi2] = oh2
            low0[gi2] = ol2
            resid[gi2] = or2
            if res < 0:
                return res
            if res < best:
                best = res
        return best

    while True:
        res = dfs(blank, 0, -1, hs[0], hs[1], hs[2])
        if res < 0:
            return -res
        bound = res


def main():
    # Grader layout: one input file in /input, answer in /output with
    # the same stem.  Fall back to stdin/stdout when /input is absent
    # (local testing).
    in_dir = "/input"
    if os.path.isdir(in_dir) and os.listdir(in_dir):
        name = sorted(os.listdir(in_dir))[0]
        with open(os.path.join(in_dir, name), "rb") as fh:
            data = fh.read()
        nums = list(map(int, data.split()))
        answers = [str(solve(nums[i:i + 16]))
                   for i in range(0, len(nums), 16)]
        os.makedirs("/output", exist_ok=True)
        stem = name[:-3] if name.endswith(".in") else name
        with open(os.path.join("/output", stem + ".out"), "w") as fh:
            fh.write("\n".join(answers) + "\n")
    else:
        nums = list(map(int, sys.stdin.buffer.read().split()))
        out = [str(solve(nums[i:i + 16])) for i in range(0, len(nums), 16)]
        sys.stdout.write("\n".join(out) + ("\n" if out else ""))


if __name__ == "__main__":
    main()
