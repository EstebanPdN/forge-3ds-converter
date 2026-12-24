"""The circuits of the Twilight's portals, whose light is read through an indirect stage.

The last material of ef_portal draws the lines of one image (its alpha) in a colour between two, chosen by a cloudy
image 32 texels wide. An indirect stage moves where the clouds are read by .7/16 texels for each step of the lines' own
brightness, up to 5.6 texels either way, so the rim and the heart of a line take their light from different places. The
PICA has no such read and the converter drops the move: a line read the clouds where a brightness of 128 would, and one
side of a portal went dark where the Mac's did not (steps 200 and 203, E254).

Nothing but the place of the clouds moves while the game runs. So the clouds become the average, at every place, of what
the texels of the lines read from there, each counted as much as it shows. Against the original's own equation over the
600 frames of its animation the light of the lines is 14.6 of 255 away on average, 20.7 before. The two rims of a line
stay one soft band: a sum of products like the castle's (native_barrier.castle) would need six terms, not three.
"""
import hashlib
import math

# source sha256: images of (the alpha of the lines, the lines that move the read, the clouds)
PORTALS = {
    '8e950119b045771688334762355c886c36c08a783aa0a7e2de511bb17c58e486': (0, 1, 2), # ef_portal, demo04_warp, demo08_portal
    '46aa4193773abc71c1af07ee23357cac0a604df892d804697b3672b8291c2218': (1, 2, 3), # Demo25_01 demo25_portal
    'e1ee8954f89d6cc9ce0845a9f1b44bc315bcf48e23879af7d9f35c206571af44': (1, 2, 3), # ef_Portal ef_brportal
    'e34baa1b86c206dccbd56538c282b7ba0a165b1dcf1a29ae5bfec3621ae20772': (0, 1, 2), # B_mgne ef_gdgate
}
STEP = .7/16 # texels a step of brightness moves the read, to the left and down


def portal(data):
    return PORTALS.get(hashlib.sha256(data).hexdigest())


def grey(bti, side):
    """The rows of a square I4 image, 0..255."""
    if bti[0] or bti[2:6] != side.to_bytes(2, 'big')*2 or bti[24] != 1:
        raise ValueError('Unexpected image of a portal')
    at = int.from_bytes(bti[28:32], 'big')
    texel = lambda x, y: bti[at + (y//8*(side//8) + x//8)*32 + y%8*4 + x%8//2] >> (0 if x & 1 else 4) & 15
    return [[17*texel(x, y) for x in range(side)] for y in range(side)]


def shares(alpha, lines):
    """How much of the light of the lines each of the sixteen brightnesses has. alpha is half as wide as lines."""
    light = [0]*16
    for y, row in enumerate(lines):
        for x, value in enumerate(row):
            light[value//17] += alpha[y//2][x//2]
    return [value/sum(light) for value in light]


def averaged(clouds, light):
    side = len(clouds)

    def read(x, y):
        left, top = math.floor(x), math.floor(y)
        a, b = x-left, y-top
        at = lambda i, j: clouds[(top+j) % side][(left+i) % side]
        return (at(0, 0)*(1-a) + at(1, 0)*a)*(1-b) + (at(0, 1)*(1-a) + at(1, 1)*a)*b
    moves = [(share, STEP*(17*n-128)) for n, share in enumerate(light)]
    return [[round(sum(share*read(x-move, y+move) for share, move in moves)) for x in range(side)] for y in range(side)]


def portal_images(which, images):
    """The model's (index, BTI, facts) with the averaged clouds, an I8 image, in the place of the clouds."""
    images = list(images)
    alpha, lines, clouds = (next(bti for index, bti, _ in images if index == n) for n in which)
    rows = averaged(grey(clouds, 32), shares(grey(alpha, 128), grey(lines, 256)))
    header = bytearray(clouds[:32])
    header[0], header[28:32] = 1, (32).to_bytes(4, 'big')
    made = bytes(header) + bytes(rows[top+y][left+x] for top in range(0, 32, 4) for left in range(0, 32, 8) for y in range(4) for x in range(8))
    return [(index, made, dict(facts, source_format=1, portal='the clouds averaged along the dropped warp')) if index == which[2] else (index, bti, facts)
            for index, bti, facts in images]
