"""Pure-Python ISO/IEC 18004 QR Code SVG generator (Byte mode, ECC Level M, V2-V16) + LAN IP helper."""
from __future__ import annotations

import base64
import socket
from typing import List, Tuple

# GF(256) tables with primitive polynomial 0x11d
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_gen_poly(deg: int) -> List[int]:
    poly = [1]
    for i in range(deg):
        nxt = [0] * (len(poly) + 1)
        factor = _EXP[i]
        for j, c in enumerate(poly):
            nxt[j] ^= c
            nxt[j + 1] ^= _gf_mul(c, factor)
        poly = nxt
    return poly


def _rs_encode(data: List[int], ec_count: int) -> List[int]:
    gen = _rs_gen_poly(ec_count)
    res = list(data) + [0] * ec_count
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data) :]


def _version_bch(ver: int) -> int:
    """Compute 18-bit Golay BCH(18, 6) version info codeword for QR versions >= 7."""
    val = ver << 12
    gen = 0x1F25
    for shift in range(5, -1, -1):
        if (val >> (shift + 12)) & 1:
            val ^= gen << shift
    return (ver << 12) | val


# ISO/IEC 18004 ECC Level M table (Versions 2-16, up to 586 bytes capacity):
# (ver, total_data_codewords, ec_per_block, b_g1, d_g1, b_g2, d_g2, align_centers)
_VERSION_SPECS: List[Tuple[int, int, int, int, int, int, int, List[int]]] = [
    (2, 28, 16, 1, 28, 0, 0, [6, 18]),
    (3, 44, 26, 1, 44, 0, 0, [6, 22]),
    (4, 64, 18, 2, 32, 0, 0, [6, 26]),
    (5, 86, 24, 2, 43, 0, 0, [6, 30]),
    (6, 108, 16, 4, 27, 0, 0, [6, 34]),
    (7, 124, 18, 4, 31, 0, 0, [6, 22, 38]),
    (8, 154, 22, 2, 38, 2, 39, [6, 24, 42]),
    (9, 182, 22, 3, 36, 2, 37, [6, 26, 46]),
    (10, 216, 26, 4, 43, 1, 44, [6, 28, 50]),
    (11, 254, 30, 1, 50, 4, 51, [6, 30, 54]),
    (12, 290, 22, 6, 36, 2, 37, [6, 32, 58]),
    (13, 334, 22, 8, 37, 1, 38, [6, 34, 62]),
    (14, 365, 24, 4, 40, 5, 41, [6, 26, 46, 66]),
    (15, 415, 24, 5, 41, 5, 42, [6, 26, 48, 70]),
    (16, 453, 28, 7, 45, 3, 46, [6, 26, 50, 74]),
]


def _encode_data_codewords(payload: bytes) -> Tuple[int, List[int]]:
    n = len(payload)
    spec = None
    for s in _VERSION_SPECS:
        ver = s[0]
        cci_bits = 8 if ver <= 9 else 16
        # 4-bit Byte mode + cci_bits + 8*n payload (+ up to 4-bit terminator)
        needed_bits = 4 + cci_bits + n * 8
        if needed_bits <= s[1] * 8:
            spec = s
            break
    if spec is None:
        raise ValueError(f"QR payload too long ({n} bytes; max supported {(_VERSION_SPECS[-1][1] - 3)} bytes).")

    ver, total_dc = spec[0], spec[1]
    cci_bits = 8 if ver <= 9 else 16
    bits: List[int] = []

    def push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    push(0b0100, 4)  # Byte mode
    push(n, cci_bits)
    for b in payload:
        push(b, 8)

    max_bits = total_dc * 8
    term = min(4, max_bits - len(bits))
    push(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw: List[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        cw.append(val)

    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(cw) < total_dc:
        cw.append(pad_bytes[idx % 2])
        idx += 1

    ec_per_block, b_g1, d_g1, b_g2, d_g2 = spec[2], spec[3], spec[4], spec[5], spec[6]
    blocks_data: List[List[int]] = []
    blocks_ec: List[List[int]] = []
    pos = 0
    for _ in range(b_g1):
        blk = cw[pos : pos + d_g1]
        pos += d_g1
        blocks_data.append(blk)
        blocks_ec.append(_rs_encode(blk, ec_per_block))
    for _ in range(b_g2):
        blk = cw[pos : pos + d_g2]
        pos += d_g2
        blocks_data.append(blk)
        blocks_ec.append(_rs_encode(blk, ec_per_block))

    max_data_len = max(d_g1, d_g2 if b_g2 > 0 else 0)
    interleaved: List[int] = []
    for i in range(max_data_len):
        for blk in blocks_data:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_per_block):
        for ec in blocks_ec:
            interleaved.append(ec[i])
    return ver, interleaved


def _build_qr_matrix(text: str) -> List[List[int]]:
    ver, codewords = _encode_data_codewords(text.encode("utf-8"))
    spec = next(s for s in _VERSION_SPECS if s[0] == ver)
    size = ver * 4 + 17
    grid = [[-1] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int, is_res: bool = True) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            if is_res:
                reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, 1)
                else:
                    set_mod(r, c, 0)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    centers = spec[7]
    for cr in centers:
        for cc in centers:
            if (cr < 8 and cc < 8) or (cr < 8 and cc > size - 9) or (cr > size - 9 and cc < 8):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_mod(cr + dr, cc + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            set_mod(6, i, val)
        if not reserved[i][6]:
            set_mod(i, 6, val)

    # Dark module + reserve format info strips
    set_mod(size - 8, 8, 1)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True

    # Version information blocks (required for versions >= 7)
    if ver >= 7:
        vbits = _version_bch(ver)
        for i in range(18):
            bit = (vbits >> i) & 1
            r = i // 3
            c = size - 11 + (i % 3)
            set_mod(r, c, bit)
            set_mod(c, r, bit)

    # Place data bits + mask 0 ((r + c) % 2 == 0)
    bit_stream: List[int] = []
    for cw in codewords:
        for s in range(7, -1, -1):
            bit_stream.append((cw >> s) & 1)

    b_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    bit = bit_stream[b_idx] if b_idx < len(bit_stream) else 0
                    b_idx += 1
                    if (r + c) % 2 == 0:
                        bit ^= 1
                    grid[r][c] = bit
        upward = not upward
        col -= 2

    # Format info for ECC M (00) + mask 0 (000) -> 101010000010010 (MSB..LSB)
    fmt_bits = "101010000010010"
    for i in range(6):
        grid[8][i] = int(fmt_bits[i])
    grid[8][7] = int(fmt_bits[6])
    grid[8][8] = int(fmt_bits[7])
    grid[7][8] = int(fmt_bits[8])
    for i in range(6):
        grid[5 - i][8] = int(fmt_bits[9 + i])

    for i in range(7):
        grid[size - 1 - i][8] = int(fmt_bits[i])
    for i in range(8):
        grid[8][size - 8 + i] = int(fmt_bits[7 + i])

    return grid


def render_qr_svg(text: str, module_px: int = 5, margin_modules: int = 3) -> str:
    """Render a crisp standalone SVG QR code for ``text``."""
    matrix = _build_qr_matrix(text)
    n = len(matrix)
    dim = (n + 2 * margin_modules) * module_px
    rects: List[str] = []
    for r in range(n):
        for c in range(n):
            if matrix[r][c] == 1:
                x = (c + margin_modules) * module_px
                y = (r + margin_modules) * module_px
                rects.append(f'<rect x="{x}" y="{y}" width="{module_px}" height="{module_px}" fill="#111111"/>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        + "".join(rects)
        + "</svg>"
    )


def render_qr_data_uri(text: str) -> str:
    svg = render_qr_svg(text)
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def get_lan_ip() -> str:
    """Best-effort local IPv4 address detection for phone QR scanning on same Wi-Fi."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"
