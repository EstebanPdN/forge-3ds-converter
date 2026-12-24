"""Offline proof for the shared yellow notice cursor."""
import hashlib
import struct

YELLOW = '74e9e07d0c6304efda3ad00e4ddb2d7f40da7c00a387902b69d78cc30764e39b'


def yellow(data):
    return hashlib.sha256(data).hexdigest()==YELLOW


def prepare_mask(bti):
    # Both animated mask generators rotate a zero-scale transform about a
    # fixed center. The displacement source samples the four center texels.
    # All are 255, hence the signed offset is +127 texels on each axis.
    # (1.5283,.5) shifted by (+127,+127) clamps to the zero corner.
    if bti[0]!=0 or bti[2:8]!=bytes.fromhex('008000600000') or bti[24]!=1:
        raise ValueError('Unexpected cursor mask')
    start=struct.unpack_from('>I',bti,28)[0]
    def sample(x,y):
        b=bti[start+((y//8)*16+x//8)*32+(y%8)*4+x%8//2]
        return 17*((b if x%2 else b>>4)&15)
    if not all(sample(x,y)==255 for x in (63,64) for y in (47,48)) or sample(127,95)!=0:
        raise ValueError('Cursor indirect sample is not constant zero')
    # Pad the bottom by repeating the last row, in the original I4 tiling.
    # The converter transforms vertex T by 96/128 before native row packing.
    header=bytearray(bti[:start])
    struct.pack_into('>H',header,4,128)
    row=b''.join(bti[start+32*(11*16+x)+28:start+32*(11*16+x+1)]*8 for x in range(16))
    return bytes(header)+bti[start:]+row*4


def track(block,meshes,bindings):
    """Four animated offset samples selected by the live vertical scroll."""
    import math
    from struct import unpack_from
    from native_mesh_pack import MOTION_PHASES
    header=unpack_from('>I',block,12)[0]
    start=header+unpack_from('>I',block,header+28)[0]
    def sample(x,y):
        x=max(0,min(x,127));y=max(0,min(y,95))
        v=block[start+((y//8)*16+x//8)*32+(y%8)*4+x%8//2]
        return 17*((v if x%2 else v>>4)&15)
    def bilinear(x,y):
        i,j=math.floor(x),math.floor(y)
        a,b=x-i,y-j
        top=(1-a)*sample(i,j)+a*sample(i+1,j)
        bottom=(1-a)*sample(i,j+1)+a*sample(i+1,j+1)
        return round(top*(1-b)+bottom*b)
    mesh,=[m for m,b in zip(meshes,bindings,strict=True) if b['source_shape']==2]
    if len(mesh['vertices'])!=4:raise ValueError('Expected four cursor vertices')
    def mask(u,v,scroll):
        # Invert the monotone vertical Hermite track. The rotation uses a
        # different slope, so treating the scroll as time causes visible drift.
        lo,hi=0.,1.
        for _ in range(24):
            x=(lo+hi)/2
            if .5*x+1.5*x*x-x*x*x < scroll:lo=x
            else:hi=x
        angle=int(32767*(1-x*x*(3-2*x))-118*278*x*(1-x)*(1-2*x))*2
        rad=((angle&65535)>>3)*math.tau/8192
        c,s=math.cos(rad),math.sin(rad)
        return bilinear(((u-.5)*c-(v-.5)*s+.5)*128-.5,
                        ((u-.5)*s+(v-.5)*c+.5+5*scroll)*96-.5)
    rows=bytearray()
    for i in range(MOTION_PHASES):
        for p in mesh['vertices']:
            u,v=p['uv'][0]
            rows.extend((255,mask(u,v,i/MOTION_PHASES),mask(u,v,(i+1)/MOTION_PHASES),128))
    return {mesh['id']:(64,bytes(rows))}
