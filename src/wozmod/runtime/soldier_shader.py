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
MOV, ADD, MAD, MUL, DP3, DP4, M4X4, NRM, IFC, ENDIF, TEXLDL = 1, 2, 4, 5, 8, 9, 20, 36, 41, 43, 95
NOT_EQUAL = 5

INPUTS = [(0, 0), (5, 0), (10, 0), (3, 0), (5, 3), (5, 4), (5, 5), (5, 1), (5, 2), (5, 6), (5, 7)]
POSITION, UV, COLOR, NORMAL, ENTRY_X, WEIGHTS, ENTRY_Y, WORLD, FIGURE = 0, 1, 2, 3, 4, 5, 6, 7, 10
OUTPUTS = [(0, 0, 15), (5, 0, 3), (10, 0, 15), (5, 1, 7), (5, 2, 7)]


def head():
    vs = [0xFFFE0300]
    for i, (u, n) in enumerate(INPUTS):
        vs += decl(u, n, V, i)
    for i, (u, n, m) in enumerate(OUTPUTS):
        vs += op(31, 0x80000000 | n << 16 | u, dst(O, i, m))
    return vs


def add_pose(weights, row):
    """Add one pose to the vertex's matrix, r5 to r7: the matrices of its four bones, by `weights`, from the texture row
    in the component `row` of the figure."""
    vs = op(MOV, dst(R, 1, 1), src(V, FIGURE, row))
    for sw in (X, Y, Z, W):
        vs += op(MOV, dst(R, 10), src(C, 5, Y))
        vs += op(MOV, dst(R, 10, 1), src(V, ENTRY_X, sw))
        vs += op(ADD, dst(R, 10, 2), src(V, ENTRY_Y, sw), src(R, 1, X))
        vs += op(MUL, dst(R, 10, 2), src(R, 10), src(C, 5, Z))
        for k in range(3):
            vs += op(TEXLDL, dst(R, 4), src(R, 10), src(S, 0))
            vs += op(MAD, dst(R, 5 + k), src(R, 4), src(R, weights, sw), src(R, 5 + k))
            if k < 2:
                vs += op(ADD, dst(R, 10, 1), src(R, 10), src(C, 5, X))
    return vs


def soldier(blend: bool):
    """The vertex shader. c0 to c3 are the view, c4 the eye, and c5 the size of a texel, 0, the texture's share of its
    greatest height, and 1. `blend` mixes a figure's two poses. A figure at a whole step has one pose, and skips the
    other's twelve texture reads."""
    vs = head() + op(31, 0x90000000, dst(S, 0))
    for k in range(3):
        vs += op(MOV, dst(R, 5 + k), src(C, 5, Y))
    if blend:
        vs += op(MOV, dst(R, 0), src(V, FIGURE, W))
        vs += op(ADD, dst(R, 2), src(C, 5, W), src(R, 0) | NEG)
        vs += op(MUL, dst(R, 3), src(V, WEIGHTS), src(R, 2))
        vs += add_pose(3, Y)
        vs += [IFC | NOT_EQUAL << 16 | 2 << 24, src(R, 0, W), src(C, 5, Y)]
        vs += op(MUL, dst(R, 3), src(V, WEIGHTS), src(R, 0))
        vs += add_pose(3, Z)
        vs += op(ENDIF)
    else:
        vs += op(MOV, dst(R, 3), src(V, WEIGHTS))
        vs += add_pose(3, Y)
    for k in range(3):
        vs += op(DP4, dst(R, 8, 1 << k), src(V, POSITION), src(R, 5 + k))
        vs += op(DP3, dst(R, 9, 1 << k), src(V, NORMAL), src(R, 5 + k))
    vs += op(MOV, dst(R, 8, 8), src(V, POSITION, W))
    for k in range(3):
        vs += op(DP4, dst(R, 0, 1 << k), src(R, 8), src(V, WORLD + k))
        vs += op(DP3, dst(R, 1, 1 << k), src(R, 9), src(V, WORLD + k))
    vs += op(MOV, dst(R, 0, 8), src(V, POSITION, W))
    vs += op(M4X4, dst(O, 0), src(R, 0), src(C, 0))
    vs += op(MOV, dst(O, 1, 3), src(V, UV))
    vs += op(MOV, dst(O, 2, 7), src(V, COLOR))
    vs += op(MOV, dst(O, 2, 8), src(V, FIGURE, X))
    vs += op(ADD, dst(O, 3, 7), src(C, 4), src(R, 0) | NEG)
    vs += op(NRM, dst(R, 2, 7), src(R, 1))
    vs += op(MOV, dst(O, 4, 7), src(R, 2))
    return vs + [65535]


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
        for name, code in [("rps", ps), ("rvs", soldier(blend=False)), ("rvs_blend", soldier(blend=True))]
    )
