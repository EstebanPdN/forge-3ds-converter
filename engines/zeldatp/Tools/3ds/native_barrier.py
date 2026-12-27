"""Barriers whose texture is read through an indirect stage, made into images the PICA reads directly.

Obj_gb: its samples are baked at texture resolution, sixteen phases of its scroll.

The golden barrier round Hyrule Castle (a scene, the fields, the town) moves its clouds by a maze drawn in black and
white: `castle` below."""
import math
from forge_core import sum_of
from collections import Counter
from functools import lru_cache
from itertools import chain

SOURCES = {
    '134720e5507412c32c3448d25958473572172c81aa9fd3e57a554aa8fae91447',
    'b7ea52d48fb8f378f716ce5bcbe1ff247cf099c57341723c0f5129ba01c16177',
}

# source sha256: (image of the maze, image of the clouds)
CASTLE = {
    'b026b7f61f3454eb5d3a69b82627588aead4e92851b2d18325988577aed956c1': (1, 2), # Demo21_02 demo21_ganonwall_cut00_gp_1
    '19e7224aaf8f6c0cc70030fc1ae871d9ca3785e11cf0fd522b0de55169146d35': (1, 2), # Y_gwall yganonwall
    '3bc2142a8d5b148d3bbc7f234695a78e26dd786343181f4dd669658e8ffe61ba': (0, 1), # V_CTGWall v_ctganonwall
    'fa4688588fc287dc485e0428c2ed50b164d829f2a94465ad2e17c5501f5bcdd8': (1, 2), # Demo26_00 demo26_gwall_cut00_gp_1
}

def castle(data):
    """(image of the maze, image of the clouds) of the golden barrier round Hyrule Castle, or None.

    Its indirect stage moves the clouds by (128 - i, i - 128) / 256 of a repeat, i the maze's intensity (its alpha is
    255 - i): black and white both read them half a repeat on in both directions, which is the same place, and only
    the way from one to the other, the edge of a line, passes the clouds between. What such a stage reads is a table
    of the place and of i, and three products hold nearly all of it: u0(place) v0(i) + u1(place) v1(i) + u2(place)
    v2(i). So the clouds become an image of u and the maze one of v, three numbers each in red, green and blue, and
    one combiner stage adds the products (dot3): two samples, no read through another image (castle_factors).
    Nothing but the fade (K2's alpha: the scene's brk; the actors only touch mat00) changes in these materials."""
    return CASTLE.get(sum_of(data))

def castle_reads(material,indirect,textures,walls):
    """(maze image, its coordinate) for each TEV stage the indirect stage moves, None for the others."""
    if indirect[1]!=1 or walls is None or indirect[5]>=8 or textures[indirect[5]]!=walls[0]:
        raise ValueError('The barrier has other indirect stages')
    reads=[]
    for stage in range(len(material)):
        way=indirect[120+12*stage:120+12*stage+9]
        if way==bytes(9):reads.append(None);continue
        if way!=bytes((0,0,7,1,0,0,0,0,0)) or textures[material[stage]['texture_slot']]!=walls[1]:
            raise ValueError('The barrier moves another image')
        reads.append((walls[0],indirect[4]))
    return reads

def turned(rows):return [list(column) for column in zip(*rows)]

def sharpened(line):
    """What a linear filter blurs to the line: the inverse of (1, 4, 1) / 6, the overlap of its tents, round the image."""
    pole=math.sqrt(3)-2;carry=0.;there=[];back=[]
    for v in line[-40:]:carry=v+pole*carry # as if it had gone round before
    for v in line:carry=v+pole*carry;there.append(carry)
    carry=0.
    for v in reversed(there[:40]):carry=pole*(carry-v)
    for v in reversed(there):carry=pole*(carry-v);back.append(6*carry)
    return back[::-1]

@lru_cache(4)
def castle_factors(maze,clouds):
    """(u, v): two images of three numbers in -1..1, u of the clouds' size and v of the maze's, whose products
    add up to clouds((128 - i) / 256 of a repeat away), 0..1. Only additions, products and roots of doubles: the
    same bytes on every computer."""
    side,wide=(math.isqrt(len(image)) for image in (maze,clouds));half=wide//2
    # i in 64ths at 4 x 4 places of each texel, read linearly.
    def finer(rows):
        return [[(8-w)*p+w*q for p,q in zip(rows[at],rows[(at+1)%len(rows)])]
                for m in range(len(rows)) for at,w in ((m-1,5),(m-1,7),(m,1),(m,3))]
    fine=turned(finer(turned(finer([list(maze[y*side:(y+1)*side]) for y in range(side)]))))
    # Every 256 / wide of i is a whole texel of the clouds; how much of the maze lies nearest to each.
    nodes=wide+1;unit=64*256//wide;share=[0.]*nodes
    for i,count in sorted(Counter(chain.from_iterable(fine)).items()):
        at,rest=divmod(i,unit);share[at]+=count*(unit-rest)
        if rest:share[at+1]+=count*rest
    total=sum(share);weight=[math.sqrt(s/total) for s in share]
    # How alike the clouds are to themselves n texels on: the products' vectors are the first three of this table.
    alike=[sum(clouds[y*wide+x]*clouds[(y+n)%wide*wide+(x-n)%wide] for y in range(wide) for x in range(wide))/65025 for n in range(nodes)]
    table=[[alike[abs(n-m)]*weight[n]*weight[m] for m in range(nodes)] for n in range(nodes)]
    vectors=[[1.]*nodes,[n-half for n in range(nodes)],[(n-half)**2 for n in range(nodes)]];sizes=[]
    for _ in range(50):
        found=[];sizes=[]
        for vector in vectors:
            vector=[sum(a*b for a,b in zip(row,vector)) for row in table]
            for other in found:
                along=sum(a*b for a,b in zip(vector,other));vector=[a-along*b for a,b in zip(vector,other)]
            size=math.sqrt(sum(a*a for a in vector));found.append([a/size for a in vector]);sizes.append(size)
        vectors=found
    u=[];v=[]
    for vector,size in zip(vectors,sizes):
        weighted=[a*b for a,b in zip(vector,weight)]
        u.append([sum(w*clouds[(y-half+n)%wide*wide+(x+half-n)%wide] for n,w in enumerate(weighted))/255 for y in range(wide) for x in range(wide)])
        knots=[sum(alike[abs(n-m)]*w for m,w in enumerate(weighted))/size for n in range(nodes)]+[0.]
        of=[(knots[at]*(unit-rest)+knots[at+1]*rest)/unit for at,rest in (divmod(i,unit) for i in range(255*64+1))]
        # The image whose linear read comes nearest to v(i): tents over the finer places, then what their overlap blurs.
        def nearest(rows):
            taps=lambda t:(rows[(4*t+k)%len(rows)] for k in range(-2,6));out=[]
            for t in range(len(rows)//4):
                out.append([(a+h+3*(b+g)+5*(c+f)+7*(d+e))/32 for a,b,c,d,e,f,g,h in zip(*taps(t))])
            return turned([sharpened(line) for line in turned(out)])
        v.append([value for row in turned(nearest(turned(nearest([[of[i] for i in row] for row in fine])))) for value in row])
    for n in range(3): # the same range in both
        both=[max(map(abs,image[n])) for image in (u,v)];scale=math.sqrt(both[1]/both[0])
        if both[0]*both[1]>1:raise ValueError('The products of the barrier leave the range')
        u[n]=[a*scale for a in u[n]];v[n]=[a/scale for a in v[n]]
    return tuple(zip(*u)),tuple(zip(*v))

def colour_bti(header,levels):
    """An opaque RGBA8 image from its levels, rows of three numbers in -1..1."""
    width,height=(int.from_bytes(header[n:n+2],'big') for n in (2,4))
    out=bytearray(header[:32]);out[0]=6;out[24]=len(levels)
    out[8:12]=bytes(4);out[12:16]=bytes(4);out[28:32]=(32).to_bytes(4,'big')
    if len(levels)>1:out[20]=3;out[22]=0;out[23]=8*(len(levels)-1) # the nearest level, linear in it
    for n,level in enumerate(levels):
        level=[tuple(max(0,min(255,math.floor((c+1)*127.5+.5))) for c in texel) for texel in level]
        for by in range(0,height>>n,4):
            for bx in range(0,width>>n,4):
                block=[level[(by+k//4)*(width>>n)+bx+k%4] for k in range(16)]
                for red,_,_ in block:out+=bytes((255,red))
                for _,green,blue in block:out+=bytes((green,blue))
    return bytes(out)

def castle_images(walls,images):
    """The model's (index, BTI, facts) with the two factors in the place of the maze and of the clouds."""
    (maze_bti,clouds_bti),images=[next(bti for index,bti,_ in images if index==n) for n in walls],list(images)
    if maze_bti[:8]!=bytes.fromhex('0302008000800101') or maze_bti[24]!=1:raise ValueError('Unexpected maze')
    if clouds_bti[:8]!=bytes.fromhex('0102004000400101') or clouds_bti[24]!=1:raise ValueError('Unexpected clouds')
    def texels(bti,side,across,size,first):
        source=bti[int.from_bytes(bti[28:32],'big'):]
        return bytes(source[((y//4)*(side//across)+x//across)*32+((y%4)*across+x%across)*size+first] for y in range(side) for x in range(side))
    maze=texels(maze_bti,128,4,2,1)
    if any(a+i!=255 for a,i in zip(texels(maze_bti,128,4,2,0),maze)):raise ValueError('Unexpected maze')
    u,v=castle_factors(maze,texels(clouds_bti,64,8,1,0))
    levels=[v];side=128
    while side>8: # plain averages: right for a factor of a product
        last=levels[-1];side//=2;wide=2*side
        levels.append([tuple(sum(last[(2*y+k//2)*wide+2*x+k%2][c] for k in range(4))/4 for c in range(3)) for y in range(side) for x in range(side)])
    new={walls[0]:colour_bti(maze_bti,levels),walls[1]:colour_bti(clouds_bti,[u])}
    return [(index,new.get(index,bti),dict(metadata,source_format=6,mip_levels=new[index][24],barrier='a factor of the clouds read through the maze') if index in new else metadata)
            for index,bti,metadata in images]

def barrier(data):
    return sum_of(data) in SOURCES

def prepare(meshes,bindings):
    for mesh,part in zip(meshes,bindings,strict=True):
        if part['source_shape']!=1:
            continue
        # The fade still clamps using the original T. Each quad covers a
        # single period of the animated sheet, sometimes from -3 to -2.
        mesh['vertices']=list(mesh['vertices'])
        for v in mesh['vertices']:
            u,t=v['uv'][0]
            if t not in (0.,1.,-3.,-2.):
                raise ValueError('Unexpected barrier quad')
            v['uv'][1]=[u*.5, t+3 if t<0 else t]

def channel(bti,w,h,lane):
    pair=bti[0]==3
    tw=4 if pair else 8
    source=bti[int.from_bytes(bti[28:32],'big'):]
    values=[]
    for y in range(h):
        for x in range(w):
            offset=((y//4)*(w//tw)+x//tw)*32+((y%4)*tw+x%tw)*(2 if pair else 1)
            values.append(source[offset+lane])
    def read(s,t):
        x,y=s*w-.5,t*h-.5
        i,j=math.floor(x),math.floor(y)
        u,v=x-i,y-j
        a,b=i%w,(i+1)%w
        c,d=(j%h)*w,((j+1)%h)*w
        return ((1-u)*values[c+a]+u*values[c+b])*(1-v)+((1-u)*values[d+a]+u*values[d+b])*v
    return read

def bake(mask,band):
    if mask[:8]!=bytes.fromhex('0302002000400101') or band[:8]!=bytes.fromhex('0102004000400101'):
        raise ValueError('Unexpected Obj_gb sampler')
    alpha=channel(mask,32,64,0)
    intensity=channel(mask,32,64,1)
    light=channel(band,64,64,0)
    # S repeats twice before the 1.5x scrolling layer repeats three times.
    # Each 64-row phase has a one-row filter guard at both ends.
    data=bytearray(256*1024*2)
    for y in range(64):
        t=(y-.5)/62
        for x in range(256):
            s=(x+.5)/128
            u=s*1.5-.25+(alpha(s,t*2-.5)-128)/128
            v=t+(intensity(s,t*2-.5)-128)/128
            morton=sum((((x>>k)&1)<<(2*k))|(((y>>k)&1)<<(2*k+1)) for k in range(3))
            for phase in range(16):
                value=round(light(u,v+phase/16))
                at=(((phase*8+y//8)*32+x//8)*64+morton)*2
                data[at]=data[at+1]=value
    return data
