"""WebM (Opus) → Ogg Opus without re-encoding.

A browser records a voice note as WebM with Opus inside (Chrome, Edge); WhatsApp plays a voice note only as Ogg Opus.
The sound is the same: only the container changes, so the Opus packets are moved from the WebM blocks into Ogg pages.
"""

import struct

# Matroska elements whose children are read in place (their size may be «unknown» in a live recording).
_MASTERS = {0x18538067, 0x1654AE6B, 0xAE, 0x1F43B675, 0xA0}
_CODEC_ID, _CODEC_PRIVATE, _SIMPLE_BLOCK, _BLOCK, _TRACK_NUMBER = 0x86, 0x63A2, 0xA3, 0xA1, 0xD7
_EBML = 0x1A45DFA3


class NotOpus(ValueError):
    pass


def _vint(b: bytes, i: int, keep_marker: bool) -> tuple[int, int, bool]:
    first = b[i]
    n = 1
    while n <= 8 and not first & (0x80 >> (n - 1)):
        n += 1
    if n > 8 or i + n > len(b):
        raise NotOpus("bad EBML")
    v = first if keep_marker else first & (0xFF >> n)
    for k in range(1, n):
        v = (v << 8) | b[i + k]
    unknown = not keep_marker and v == (1 << (7 * n)) - 1
    return v, i + n, unknown


def _packets(webm: bytes) -> tuple[bytes | None, list[bytes]]:
    if len(webm) < 4 or int.from_bytes(webm[:4], "big") != _EBML:
        raise NotOpus("not WebM")
    i, head, codec, out, track = 0, None, None, [], None
    while i < len(webm):
        eid, i, _ = _vint(webm, i, True)
        if i >= len(webm):
            break
        size, i, unknown = _vint(webm, i, False)
        if eid in _MASTERS:
            continue  # read its children next
        if unknown or i + size > len(webm):
            size = len(webm) - i  # the recording was cut: take what is there
        data = webm[i:i + size]
        i += size
        if eid == _CODEC_ID:
            codec = data.rstrip(b"\0").decode("ascii", "replace")
        elif eid == _CODEC_PRIVATE:
            head = data
        elif eid == _TRACK_NUMBER and track is None:
            track = int.from_bytes(data, "big")
        elif eid in (_SIMPLE_BLOCK, _BLOCK) and len(data) > 4:
            num, j, _ = _vint(data, 0, False)
            if track is not None and num != track:
                continue
            if data[j + 2] & 0x06:
                raise NotOpus("laced blocks")
            out.append(data[j + 3:])
    if codec != "A_OPUS":
        raise NotOpus("not Opus")
    return head, out


def _samples(p: bytes) -> int:
    if not p:
        return 0
    cfg, code = p[0] >> 3, p[0] & 3
    if cfg < 12:
        per = (480, 960, 1920, 2880)[cfg % 4]
    elif cfg < 16:
        per = (480, 960)[cfg % 2]
    else:
        per = (120, 240, 480, 960)[cfg % 4]
    frames = 1 if code == 0 else 2 if code in (1, 2) else (p[1] & 0x3F if len(p) > 1 else 0)
    return per * frames


def _crc_table() -> list[int]:
    t = []
    for n in range(256):
        r = n << 24
        for _ in range(8):
            r = ((r << 1) ^ 0x04C11DB7) if r & 0x80000000 else (r << 1)
        t.append(r & 0xFFFFFFFF)
    return t


_CRC = _crc_table()


def _crc(data: bytes) -> int:
    c = 0
    for x in data:
        c = ((c << 8) ^ _CRC[((c >> 24) ^ x) & 0xFF]) & 0xFFFFFFFF
    return c


def _page(packet: bytes, granule: int, serial: int, seq: int, flags: int) -> bytes:
    lacing = [255] * (len(packet) // 255) + [len(packet) % 255]
    if len(lacing) > 255:
        raise NotOpus("packet too large")
    hdr = b"OggS" + struct.pack("<BBqIIIB", 0, flags, granule, serial, seq, 0, len(lacing)) + bytes(lacing)
    page = hdr + packet
    crc = _crc(page)
    return page[:22] + struct.pack("<I", crc) + page[26:]


def webm_to_ogg(webm: bytes) -> bytes:
    head, packets = _packets(webm)
    packets = [p for p in packets if p]
    if not packets:
        raise NotOpus("no sound")
    if not head or not head.startswith(b"OpusHead"):
        head = b"OpusHead" + struct.pack("<BBHIhB", 1, 1, 312, 48000, 0, 0)
    serial = 0x1E0E
    vendor = b"One English"
    tags = b"OpusTags" + struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", 0)
    pages = [_page(head, 0, serial, 0, 0x02), _page(tags, 0, serial, 1, 0)]
    granule = 0
    for n, p in enumerate(packets):
        granule += _samples(p)
        pages.append(_page(p, granule, serial, n + 2, 0x04 if n == len(packets) - 1 else 0))
    return b"".join(pages)
