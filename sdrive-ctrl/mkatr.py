#!/usr/bin/env python3
"""Rebuild an SDRIVE.ATR (720 x 128 B, DOS 2.0S) from a base ATR, replacing selected files.

usage: mkatr.py base.atr out.atr [NAME.EXT=file ...]

Boot sectors and all files are taken from base.atr (order preserved, so SDRIVE.COM stays
first at sector 4); NAME.EXT=file replaces or appends a file. Start sectors in the boot
menu table are updated to the new layout.
"""
import sys

SECSIZE, NSECS, DATA = 128, 720, 125
VTOC, DIR0, NDIR = 360, 361, 8
MENU_KEYS = bytes([0x1F, 0x1E, 0x1A, 0x18, 0x1D])


def dos_name(name):
    base, _, ext = name.upper().partition(".")
    return (base.ljust(8) + ext.ljust(3)).encode("ascii")


def read_atr(path):
    raw = open(path, "rb").read()
    if raw[:2] != b"\x96\x02" or (raw[4] | raw[5] << 8) != SECSIZE:
        sys.exit(f"{path}: not a 128-byte-sector ATR")
    data = raw[16:]
    sec = lambda n: data[(n - 1) * SECSIZE:n * SECSIZE]
    files = []
    for s in range(DIR0, DIR0 + NDIR):
        d = sec(s)
        for i in range(0, SECSIZE, 16):
            e = d[i:i + 16]
            if e[0] == 0:
                break
            if e[0] & 0x80:
                continue
            start, content, n = e[3] | e[4] << 8, b"", e[3] | e[4] << 8
            while n:
                b = sec(n)
                content += b[:b[127]]
                n = (b[125] & 3) << 8 | b[126]
            files.append([e[5:16], start, content])
    return sec(1) + sec(2) + sec(3), files


def build(boot, files):
    img = bytearray(NSECS * SECSIZE)
    img[:3 * SECSIZE] = boot
    used = set(range(1, 4)) | set(range(VTOC, DIR0 + NDIR))
    nxt = 4
    dirents = bytearray(NDIR * SECSIZE)
    for fid, (name, _, content) in enumerate(files):
        chunks = [content[i:i + DATA] for i in range(0, len(content), DATA)] or [b""]
        secs = []
        while len(secs) < len(chunks):
            if nxt >= NSECS:
                sys.exit("disk full")
            if nxt not in used:
                secs.append(nxt)
                used.add(nxt)
            nxt += 1
        for k, (s, c) in enumerate(zip(secs, chunks)):
            link = secs[k + 1] if k + 1 < len(secs) else 0
            blk = bytearray(SECSIZE)
            blk[:len(c)] = c
            blk[125] = fid << 2 | link >> 8
            blk[126] = link & 0xFF
            blk[127] = len(c)
            img[(s - 1) * SECSIZE:s * SECSIZE] = blk
        dirents[fid * 16:fid * 16 + 16] = (
            bytes([0x42, len(secs) & 0xFF, len(secs) >> 8, secs[0] & 0xFF, secs[0] >> 8]) + name)
        files[fid].append(secs[0])
    img[(DIR0 - 1) * SECSIZE:(DIR0 - 1 + NDIR) * SECSIZE] = dirents
    vtoc = bytearray(SECSIZE)
    free = [n for n in range(NSECS) if n and n not in used]
    vtoc[0], vtoc[1], vtoc[2] = 2, 707 & 0xFF, 707 >> 8
    vtoc[3], vtoc[4] = len(free) & 0xFF, len(free) >> 8
    for n in free:
        vtoc[10 + n // 8] |= 0x80 >> (n % 8)
    img[(VTOC - 1) * SECSIZE:VTOC * SECSIZE] = vtoc
    return img


def patch_menu(img, files):
    pos = bytes(img[:3 * SECSIZE]).find(MENU_KEYS)
    if pos < 0:
        print("warning: boot menu table not found, start sectors not updated")
        return
    lo, hi = pos + 5, pos + 10
    remap = {old: new for _, old, _, new in files}
    for i in range(5):
        old = img[lo + i] | img[hi + i] << 8
        if old in remap:
            img[lo + i], img[hi + i] = remap[old] & 0xFF, remap[old] >> 8
        else:
            print(f"warning: boot menu entry {i + 1} -> sector {old} matches no file")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    boot, files = read_atr(sys.argv[1])
    for arg in sys.argv[3:]:
        name, _, path = arg.partition("=")
        key, content = dos_name(name), open(path, "rb").read()
        for f in files:
            if f[0] == key:
                f[2] = content
                break
        else:
            files.append([key, -1, content])
    if len(files) > NDIR * 8:
        sys.exit("too many files")
    img = build(boot, files)
    patch_menu(img, files)
    hdr = bytearray(16)
    hdr[0:2] = b"\x96\x02"
    paras = len(img) // 16
    hdr[2], hdr[3], hdr[6] = paras & 0xFF, paras >> 8 & 0xFF, paras >> 16
    hdr[4] = SECSIZE
    open(sys.argv[2], "wb").write(hdr + img)

    _, check = read_atr(sys.argv[2])
    for (name, _, content, start), (cname, cstart, ccontent) in zip(files, check):
        assert (name, start, content) == (cname, cstart, ccontent), name
        print(f"{name.decode():11s}  sector {start:3d}  {len(content):5d} B")


if __name__ == "__main__":
    main()
