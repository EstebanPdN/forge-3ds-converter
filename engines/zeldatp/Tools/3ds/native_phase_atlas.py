"""Offline conversion of the scrolling two-image sun mask to one L8 atlas."""
from hashlib import sha256
from math import floor

# The declaration, texture slots, geometry footprint and channel swizzles are
# part of the recipe. Never silently apply it to a lookalike or another model.
SUN_SHA = 'c5b7269c8791d72255ee961b47d25fa61aff892573395c148915616b7bce613b'


def sun_source(data):
    return sha256(data).hexdigest() == SUN_SHA


def i4(bti):
    if len(bti) != 32 + 2048 or bti[0] or bti[2:6] != b'\0@\0@' or bti[24] != 1:
        raise ValueError('Expected a single 64 by 64 I4 level')
    values = []
    for y in range(64):
        for x in range(64):
            byte = bti[32 + ((y//8)*8+x//8)*32 + (y%8)*4 + (x%8)//2]
            values.append(((byte if x%2 else byte >> 4) & 15) * 17)
    return values


def linear(values, x, y, repeat):
    left, top = floor(x), floor(y)
    a, b = x-left, y-top
    if repeat:
        x0, x1, y0, y1 = left%64, (left+1)%64, top%64, (top+1)%64
    else:
        x0, x1 = max(0,min(left,63)), max(0,min(left+1,63))
        y0, y1 = max(0,min(top,63)), max(0,min(top+1,63))
    upper = values[y0*64+x0]*(1-a) + values[y0*64+x1]*a
    lower = values[y1*64+x0]*(1-a) + values[y1*64+x1]*a
    return upper*(1-b) + lower*b


def bake(base, noise):
    # Each tile contains 64 texels of image and a 32-texel guard on all sides.
    # The original quad covers [-.429,1.429] on each axis. Its outermost samples
    # therefore never filter into an adjacent tile.
    if base[6:8] != b'\0\0' or noise[6:8] != b'\1\1':
        raise ValueError('Unexpected sun sampler')
    mask, motion = i4(base), i4(noise)
    # The warp moves at most 3.6 texels vertically and .8 horizontally.
    # Both clamped outer rows and columns are black. Skip only zero support.
    if any(mask[p] for i in range(64) for p in (i,4032+i,i*64,i*64+63)):
        raise ValueError('Sun mask needs nonzero border samples')
    atlas = bytearray(1024*1024)
    spread = [sum(((n >> bit)&1) << (2*bit) for bit in range(3)) for n in range(8)]
    # A phase step moves the second coordinate by exactly one repeated texel.
    # Precompute all offsets for each x and reuse them across the 64 phases.
    for x in range(-1,65):
        noise_x = (x-31.5)*.1 + 31.5
        offsets = [linear(motion,noise_x,k,True)-128 for k in range(64)]
        for y in range(-4,68):
            # The pre-scaled T is 3*(y-31.5)+31.5, an integer at texel centers.
            for phase in range(64):
                delta = offsets[(3*y-63+phase)%64]
                # Match the port's quantized matrix and five-bit scale field.
                value = round(linear(mask,x+delta*102/16384,y+delta*460/16384,False))
                u, v = (phase%8)*128+32+x, (phase//8)*128+32+y
                pos = (v//8*128+u//8)*64 + spread[u%8]+2*spread[v%8]
                atlas[pos] = value
    return bytes(atlas)
