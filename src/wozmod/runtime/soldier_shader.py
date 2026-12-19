"""Assemble shader model 3 tokens for instanced soldier bodies and weapon parts."""


def dst(k, i, mask=15):
    return 0x80000000 | (k % 8 << 28) | (k // 8 << 11) | (mask << 16) | i


def src(k, i, sw=0xE4):
    return dst(k, i, sw)


def op(code, *xs):
    return [code | len(xs) << 24, *xs]


def decl(usage, idx, k, i):
    return op(31, 0x80000000 | idx << 16 | usage, dst(k, i))


R, V, C, O, S = 0, 1, 2, 6, 10
X, Y, Z, W = 0x00, 0x55, 0xAA, 0xFF
NEG = 0x1000000
MOV, ADD, MAD, MUL, DP3, DP4, M4X4, NRM, TEXLDL = 1, 2, 4, 5, 8, 9, 20, 36, 95

INPUTS = [(0, 0), (5, 0), (10, 0), (5, 1), (5, 2), (5, 3), (3, 0), (5, 4), (5, 5)]
OUTPUTS = [(0, 0, 15), (5, 0, 3), (10, 0, 15), (5, 1, 7), (5, 2, 7)]


def head():
    vs = [0xFFFE0300]
    for i, (u, n) in enumerate(INPUTS):
        vs += decl(u, n, V, i)
    for i, (u, n, m) in enumerate(OUTPUTS):
        vs += op(31, 0x80000000 | n << 16 | u, dst(O, i, m))
    return vs


def tail(vs, pos, nrm):
    """World position from the model-space position `pos` (rotate by the figure's facing, add its position),
    the outputs, and the normal from `nrm` (rotated the same way). r0, r1, r2 are free."""
    vs += op(MUL, dst(R, 0, 5), src(R, pos), src(V, 4, X))
    vs += op(MAD, dst(R, 0, 1), src(R, pos, Z), src(V, 3, W), src(R, 0, X))
    vs += op(MAD, dst(R, 0, 4), src(R, pos, X) | NEG, src(V, 3, W), src(R, 0, Z))
    vs += op(MOV, dst(R, 0, 2), src(R, pos))
    vs += op(ADD, dst(R, 0, 7), src(R, 0), src(V, 3))
    vs += op(MOV, dst(R, 0, 8), src(V, 0, W))
    vs += op(M4X4, dst(O, 0), src(R, 0), src(C, 0))
    vs += op(MOV, dst(O, 1), src(V, 1))
    vs += op(MOV, dst(O, 2, 7), src(V, 2))
    vs += op(MOV, dst(O, 2, 8), src(V, 4, Y))
    vs += op(ADD, dst(O, 3, 7), src(C, 4), src(R, 0) | NEG)
    vs += op(MUL, dst(R, 0, 5), src(R, nrm), src(V, 4, X))
    vs += op(MAD, dst(R, 0, 1), src(R, nrm, Z), src(V, 3, W), src(R, 0, X))
    vs += op(MAD, dst(R, 0, 4), src(R, nrm, X) | NEG, src(V, 3, W), src(R, 0, Z))
    vs += op(MOV, dst(R, 0, 2), src(R, nrm))
    vs += op(NRM, dst(R, 2, 7), src(R, 0))
    vs += op(MOV, dst(O, 4, 7), src(R, 2))
    return vs + [65535]


def evaluated():
    vs = head() + op(31, 0x90000000, dst(S, 0))
    vs += op(MOV, dst(R, 8), src(C, 5, Y))  # skinned position
    vs += op(MOV, dst(R, 9), src(C, 5, Y))  # skinned normal
    for sw in (X, Y, Z, W):
        vs += op(
            ADD, dst(R, 10, 1), src(V, 5, sw), src(C, 5, Y)
        )  # u of the entry's first texel
        vs += op(
            ADD, dst(R, 10, 2), src(V, 4, W), src(V, 8, sw)
        )  # v of the entry's line in the figure's pose
        vs += op(MOV, dst(R, 10, 12), src(C, 5, Y))  # lod 0
        for k in range(3):
            vs += op(TEXLDL, dst(R, 4), src(R, 10), src(S, 0))
            vs += op(DP4, dst(R, 5, 1 << k), src(V, 0), src(R, 4))
            vs += op(DP3, dst(R, 6, 1 << k), src(V, 6), src(R, 4))
            if k < 2:
                vs += op(ADD, dst(R, 10, 1), src(R, 10), src(C, 5, X))
        vs += op(MAD, dst(R, 8, 7), src(R, 5), src(V, 7, sw), src(R, 8))
        vs += op(MAD, dst(R, 9, 7), src(R, 6), src(V, 7, sw), src(R, 9))
    return tail(vs, 8, 9)


ps = (
    [0xFFFF0300] + decl(5, 0, 1, 0) + decl(10, 0, 1, 1) + op(31, 0x90000000, dst(10, 0))
)
ps += (
    op(66, dst(0, 0), src(1, 0), src(10, 0))
    + op(5, dst(8, 0), src(0, 0), src(1, 1))
    + [65535]
)


def shader_header() -> str:
    return "".join(
        "static const u32 " + name + "[]={" + ",".join(map(hex, code)) + "};\n"
        for name, code in [("rps", ps), ("rvs", evaluated())]
    )
