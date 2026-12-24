"""Refine only rigid surfaces that undersample an offset texture.

The converter splits shared edges once. New points interpolate the source
attributes before the phase track is calculated, never the warped UVs.
"""
from hashlib import sha256
from math import floor

# Bounded by the resident mesh budget, including all 128 animation phases.
# Each entry gives (shape, number of uniform bisections).
SURFACES = {
    '18afbf5246503b1e0232ab28e02bd5f606dbadc8167332b28a87905115647bf5': (0, 3),  # Lakebed pool
    'f45a52d9c10dd46717ff895abdb67735dedc93601c688301e75781d4c715c500': (0, 3),  # City in the Sky
    'b8c896e573faddd6ddce1c5abae757f58582517003983fc907a139161c4c7cea': (0, 2),  # Zora's Domain
    '586231d86c6e930ab45c0e761b22c17b57134c07db1ddd968c8b6e20ed569ff8': (0, 5),  # heat haze
    '758c3778fc6c62718640367bf69a3cba0ca0f16e539cc4b93b3a0065193d4161': (0, 5),  # underwater
}

# Surfaces whose offset picture never moves against them: the offsets go into
# the refined mesh, and the game has nothing to sample or to draw for them.
# The picture hangs on a coordinate set past the three of a native vertex, so
# the producer cannot bend them again (it counts them as "coordinate").
# reads: {coordinate set: size of the picture it reads}, both sets only slid.
BENT = {
    # Demo18, the ground lit up by the spirit: the bend tears the edge of the light.
    '9500509e5208dba9a0685900877c1a9b331bb5da3e8ab77794965efb1250ef53': dict(
        shape=1, levels=2, attribute=16, image=8, step=3/1024*16, reads={0: (8,16), 1: (8,16)}),
}

def subdivide(mesh, levels):
    vertices = mesh['vertices']
    first = vertices[0]
    if any(v['weights'] != [255,0,0,0] or v['bones'] != first['bones'] for v in vertices):
        raise ValueError('Refraction requires one rigid joint')
    def midpoint(a, b):
        key = min(a,b), max(a,b)
        if key not in cache:
            va, vb = vertices[a], vertices[b]
            def mean(x,y):
                return [(i+j)*.5 for i,j in zip(x,y,strict=True)]
            v = dict(va)
            for field in ('position','normal'):
                v[field] = mean(va[field],vb[field])
            v['uv'] = [mean(x,y) for x,y in zip(va['uv'],vb['uv'],strict=True)]
            v['color'] = [round(x) for x in mean(va['color'],vb['color'])]
            cache[key] = len(vertices)
            vertices.append(v)
        return cache[key]
    for _ in range(levels):
        cache = {}
        out = []
        old = mesh['indices']
        if len(old)*4>65535 or len(old)%3:
            raise ValueError('Refraction triangle budget')
        for i in range(0,len(old),3):
            a,b,c = old[i:i+3]
            ab,bc,ca = midpoint(a,b),midpoint(b,c),midpoint(c,a)
            out.extend((a,ab,ca, ab,b,bc, ca,bc,c, ab,bc,ca))
        mesh['indices'] = out
    if len(vertices)>2048:
        raise ValueError('Refraction vertex budget')

def refine(data, meshes, bindings):
    rule = SURFACES.get(sha256(data).hexdigest())
    if rule is None:
        return
    shape,levels = rule
    mesh, = [m for m,b in zip(meshes,bindings,strict=True) if b['source_shape']==shape]
    subdivide(mesh,levels)

def bent_sources(data):
    """{shape: attributes whose array index bend() needs with each vertex}"""
    rule = BENT.get(sha256(data).hexdigest())
    return {rule['shape']: (rule['attribute'],)} if rule else {}

def intensity(block, image):
    """Bilinear reader (0 to 255) of a repeating I4 picture of TEX1."""
    at = int.from_bytes(block[12:16],'big')+32*image
    width,height = [int.from_bytes(block[at+n:at+n+2],'big') for n in (2,4)]
    if block[at]!=0 or block[at+6:at+8]!=b'\1\1' or width%8 or height%8:
        raise ValueError('Expected a repeating I4 offset picture')
    texels = at+int.from_bytes(block[at+28:at+32],'big')
    def texel(x,y):
        x,y = x%width,y%height
        pair = block[texels+(y//8*(width//8)+x//8)*32+y%8*4+x%8//2]
        return (pair&15 if x%2 else pair>>4)*17
    def read(s,t):
        x,y = s*width-.5,t*height-.5
        i,j = floor(x),floor(y)
        u,v = x-i,y-j
        return ((texel(i,j)*(1-u)+texel(i+1,j)*u)*(1-v) +
                (texel(i,j+1)*(1-u)+texel(i+1,j+1)*u)*v)
    return read

def bend(data, block, arrays, meshes, bindings):
    rule = BENT.get(sha256(data).hexdigest())
    if rule is None:
        return
    mesh, = [m for m,b in zip(meshes,bindings,strict=True) if b['source_shape']==rule['shape']]
    for v in mesh['vertices']:
        v['uv'].append(arrays.fetch(rule['attribute'],*v.pop('source')))
    subdivide(mesh,rule['levels'])
    level = intensity(block,rule['image'])
    for v in mesh['vertices']:
        offset = (level(*v['uv'].pop())-128)*rule['step']
        for n,(width,height) in rule['reads'].items():
            s,t = v['uv'][n]
            v['uv'][n] = [s+offset/width,t+offset/height]
