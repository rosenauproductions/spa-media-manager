"""A fixed "TV profile" (EDID) for TVs whose own profile can't be read over the HDMI cable.

When the Pi can't read the TV's EDID (bad cable, extender, soundbar in between), Linux
treats the TV as a plain monitor: no HDMI sound, odd modes, and the screen gets re-checked
(and can blank) every few seconds. This profile says: an HDMI TV with stereo sound that
takes 1080p and 720p at 60/50 Hz, which every HD TV does.

  python -m spa.edid /lib/firmware/edid/spacast.bin
"""
from __future__ import annotations

import sys
from pathlib import Path

DTD_1080P60 = bytes.fromhex("023A80187138 2D40582C4500C48E2100001E".replace(" ", ""))
DTD_720P60 = bytes.fromhex("011D007251D01E206E285500C48E2100001E")


def _checksum(block: bytearray) -> bytearray:
    block[127] = (256 - sum(block[:127]) % 256) % 256
    return block


def _text(tag: int, text: str) -> bytes:
    body = text.encode()[:13]
    body = body + (b"\n" + b" " * (12 - len(body)) if len(body) < 13 else b"")
    return bytes([0, 0, 0, tag, 0]) + body


def build() -> bytes:
    b = bytearray(128)
    b[0:8] = bytes.fromhex("00FFFFFFFFFFFF00")
    # manufacturer "SPC" (5-bit letters), product 0xCA57, serial 1, week 50, year 2026
    m = ((ord("S") - 64) << 10) | ((ord("P") - 64) << 5) | (ord("C") - 64)
    b[8:10] = m.to_bytes(2, "big")
    b[10:12] = (0xCA57).to_bytes(2, "little")
    b[12:16] = (1).to_bytes(4, "little")
    b[16], b[17] = 50, 2026 - 1990
    b[18], b[19] = 1, 3  # EDID 1.3
    b[20] = 0x80  # digital input
    b[21], b[22] = 0x50, 0x2D  # 80 x 45 cm
    b[23] = 0x78  # gamma 2.2
    b[24] = 0x0A  # RGB colour, preferred timing in DTD 1
    b[25:35] = bytes.fromhex("EE91A3544C99260F5054")  # sRGB-ish chromaticity
    b[35:38] = bytes([0x20, 0x00, 0x00])  # 640x480@60
    b[38:54] = bytes([0x01, 0x01] * 8)  # no standard timings
    b[54:72] = DTD_1080P60
    b[72:90] = DTD_720P60
    b[90:108] = bytes.fromhex("000000FD00173D0F440F000A202020202020")  # 23-61 Hz, 15-68 kHz, 150 MHz
    b[108:126] = _text(0xFC, "SpaCast TV")
    b[126] = 1  # one extension block
    base = _checksum(b)

    blocks = bytearray()
    blocks += bytes([0x40 | 5]) + bytes([0x90, 4, 31, 19, 3])  # video: 1080p60 (native), 720p60, 1080p50, 720p50, 480p
    blocks += bytes([0x20 | 3]) + bytes([0x09, 0x07, 0x07])  # audio: LPCM 2ch, 32/44.1/48 kHz, 16/20/24 bit
    blocks += bytes([0x80 | 3]) + bytes([0x01, 0x00, 0x00])  # speakers: front left/right
    blocks += bytes([0x60 | 5]) + bytes([0x03, 0x0C, 0x00, 0x10, 0x00])  # HDMI VSDB, physical address 1.0.0.0
    c = bytearray(128)
    c[0], c[1] = 0x02, 0x03
    c[2] = 4 + len(blocks)  # DTDs start after the data blocks
    c[3] = 0x40 | 0x00  # basic audio supported
    c[4:4 + len(blocks)] = blocks
    off = 4 + len(blocks)
    c[off:off + 18] = DTD_720P60
    ext = _checksum(c)
    return bytes(base + ext)


def is_valid(data: bytes) -> bool:
    return len(data) >= 128 and data[:8] == bytes.fromhex("00FFFFFFFFFFFF00") and sum(data[:128]) % 256 == 0


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    out = Path(argv[0] if argv else "spacast-edid.bin")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
