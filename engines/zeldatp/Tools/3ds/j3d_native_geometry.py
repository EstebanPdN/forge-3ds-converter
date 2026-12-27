#!/usr/bin/env python3
"""Offline J3D geometry -> native meshes. Never used by the 3DS renderer."""
import argparse
from array import array
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import struct
from forge_core import Points, sum_of
import forge_core
from native_mesh_pack import compile_pack,VERTEX,MAX_MODEL_PARTS

class Unsupported(ValueError):pass

# Matrices one piece may use (native/contracts.hpp): paletteSize, and
# separateNormals where the piece must bring its own normal matrices.
PALETTE,WITH_NORMALS=16,8

# Fewest indices worth a draw of their own (alone). A draw costs the CPU 58 us;
# an index the GPU 0.155 us, and less in the draw this saves, which has no
# lights. The CPU is the limit in most rooms, so the GPU has to win several times that.
ALONE=2000

# Light spirits that every cutscene showing them draws depth first
# (mDoExt_invisibleModel: the actor gets message 0x0101 with the model,
# d_a_demo00.cpp field_0x6b4). Only the nearest surface is coloured then,
# however a shape is cut. By the model's sha256; see layered_shapes.
DEPTH_FIRST={
    'd7327383895367a151ffa6482456bbe81d9c0aca04ab059a0b4c88a6b4671ede', # Demo14_00 seic
    '2779ff24258a095d9beeb918684b8ad79176242b40bc88c2b855903fdaa53023', # Demo28_03 seia (gp_2)
    'cf4ac56b8d4b0bbe3dd63006f6d53c8214e81e45878dda8c9eb9a405b17a7688', # Demo28_03 seib
    '65d0d6487c6bdb053494b638e1db73092d6505df290ceb967e0df11eedede3ac', # Demo28_03 seic
    'a3bd6907751d0e550e0367b58f7695845338f2c93cf281b211fc76811ab7e789', # Demo30_01 seia
    'd4acaeb1b61c921a811dec7b89b404c45edf421992dfe52b34bf3fc00b1689b1', # Demo30_01 seib
    '991bdaaa2a0cc03206f2c3255999b60e920499dd6bbca79575d2d0a2ef9ca798', # Demo30_01 seic
    '1dc8bd26c5102b6f642b5984f41b8597e630ba36d25475441791f01de839cc28', # Demo30_01 seid
}

def need(value,message):
    if not value:raise ValueError(message)

def span(data,offset,size):
    need(0<=offset<=len(data) and 0<=size<=len(data)-offset,'J3D span outside block')
    return data[offset:offset+size]

def u16(data,offset):return int.from_bytes(span(data,offset,2),'big')
def u32(data,offset):return int.from_bytes(span(data,offset,4),'big')

def sections(data):
    need(32<=len(data)<=64<<20 and data[:8] in (b'J3D2bmd3',b'J3D2bdl4'),'Unsupported J3D model header')
    need(u32(data,8)==len(data) and 1<=u32(data,12)<=16,'J3D file size/block count')
    result={};at=32
    for _ in range(u32(data,12)):
        kind=span(data,at,4).decode('ascii');size=u32(data,at+4)
        need(size>=8 and kind not in result,'J3D block size/duplicate')
        result[kind]=span(data,at,size);at+=size
    need(at==len(data),'Unexpected J3D trailing bytes')
    need(all(k in result for k in ['VTX1','SHP1','DRW1','JNT1']),'Missing J3D geometry/pose block')
    return result

class Arrays:
    def __init__(self,data):
        self.data=data;span(data,0,64);self.formats={};self.known={}
        at=u32(data,8)
        need(64<=at<=len(data)-16,'Vertex format offset outside data region')
        for _ in range(32):
            attr=u32(data,at)
            if attr==255:break
            need(attr not in self.formats,'Duplicate vertex format')
            self.formats[attr]=(u32(data,at+4),u32(data,at+8),span(data,at+12,1)[0]);at+=16
        else:raise ValueError('Unterminated vertex formats')
        pointers=[u32(data,x) for x in range(12,64,4)]
        need(all(not p or 64<=p<=len(data) for p in pointers),'Vertex array pointer outside data region')
        self.offsets={9:pointers[0],10:pointers[1],11:pointers[3],12:pointers[4],**{13+i:pointers[5+i] for i in range(8)}}
        self.ends={p:min([x for x in pointers if x>p]+[len(data)]) for p in pointers if p}

    def layout(self,attr):
        if attr not in self.formats:raise ValueError('Missing used vertex format')
        count,kind,fraction=self.formats[attr]
        if attr==9:need(count in (0,1),'Position component count');components=2+count
        elif attr==10:
            if count!=0:raise Unsupported('NBT/three-index normal encoding needs native tangent support')
            if kind not in (1,3,4):raise Unsupported('Unsigned source normal encoding')
            components=3
        elif attr==11:
            need(count in (0,1) and kind<=5,'Color format/count')
            if count!=int(kind>=3):raise Unsupported('Source color component/encoding mismatch')
            return (2,3,4,2,3,4)[kind]
        # TEX3..TEX7 (16..20) are parsed and dropped: the native vertex keeps
        # three UV sets and j3d_native_materials refuses generator sources
        # above TEX2, so a kept stage can never read a dropped set.
        elif 13<=attr<=20:need(count in (0,1),'UV component count');components=1+count
        else:raise Unsupported('Native vertex ABI does not preserve attribute '+str(attr))
        need(kind<=4 and fraction<=31,'Numeric vertex format')
        return components*(1,1,2,2,4)[kind]

    def decode(self,attr,raw):
        count,kind,fraction=self.formats[attr]
        if attr==11:
            if kind==0:
                word=int.from_bytes(raw,'big');r=(word>>11)&31;g=(word>>5)&63;b=word&31;return [(r<<3)|(r>>2),(g<<2)|(g>>4),(b<<3)|(b>>2),255]
            if kind in (1,2):return list(raw[:3])+[255]
            if kind==3:return [((int.from_bytes(raw,'big')>>shift)&15)*17 for shift in [12,8,4,0]]
            if kind==4:return [(((int.from_bytes(raw,'big')>>shift)&63)<<2)|((int.from_bytes(raw,'big')>>shift)&63)>>4 for shift in [18,12,6,0]]
            return list(raw)
        components=(3 if attr==10 else 2+count if attr==9 else 1+count)
        scale=1 if kind==4 else 2**-(6 if attr==10 and kind==1 else 14 if attr==10 and kind==3 else fraction)
        result=[x*scale for x in struct.unpack('>'+('BbHhf'[kind])*components,raw)]
        need(all(map(math.isfinite,result)),'Nonfinite source attribute')
        return result+[0.]*(3-len(result) if attr==9 else 2-len(result) if attr>=13 else 0)

    def fetch(self,attr,index):
        if (attr,index) not in self.known:self.known[attr,index]=self.read(attr,index)
        return self.known[attr,index][:] # Some change their vertices.

    def read(self,attr,index):
        size=self.layout(attr);offset=self.offsets.get(attr,0)
        need(offset>0 and offset in self.ends,'Missing used vertex array')
        start=offset+index*size;need(start+size<=self.ends[offset],'Vertex array index outside bounded array')
        return self.decode(attr,span(self.data,start,size))

def descriptor(block,at,arrays):
    result={};seen=set()
    for _ in range(32):
        attr,kind=u32(block,at),u32(block,at+4);at+=8
        if attr==255:break
        need(attr not in seen and 0<=attr<=20 and kind in (0,1,2,3),'Vertex descriptor duplicate/type')
        seen.add(attr)
        if kind==0:continue
        if attr==0:need(kind==1,'Indexed matrix selector unsupported')
        elif attr<=8:
            # TEXnMTXIDX: a per-vertex texture matrix (skinned environment
            # maps). The native programs generate those coordinates from the
            # posed normal of the vertex's own bones, so the byte is skipped.
            need(kind==1,'Indexed texture matrix selector unsupported')
        else:arrays.layout(attr)
        result[attr]=kind
    else:raise ValueError('Unterminated vertex descriptor')
    need(9 in result,'Shape lacks position')
    return sorted(result.items())

def topology(primitive,count):
    if primitive==0x90:
        need(count>=3 and count%3==0,'Triangle vertex count');return [(i,i+1,i+2) for i in range(0,count,3)]
    if primitive==0x80:
        need(count>=4 and count%4==0,'Quad vertex count');return [t for i in range(0,count,4) for t in [(i,i+1,i+2),(i+2,i+3,i)]]
    if primitive in (0x98,0xa0):
        need(count>=3,'Strip/fan vertex count')
        return [(i-2,i-1,i) if i%2==0 else (i-1,i-2,i) for i in range(2,count)] if primitive==0x98 else [(0,i-1,i) for i in range(2,count)]
    raise Unsupported('Non-triangle primitive/state command '+hex(primitive))

def packets(data,desc,arrays,matrixSlots,keep=()):
    """keep: attributes whose array index stays with each vertex (native_deform_map.py)."""
    need(all(dict(desc).get(attr,0)>1 for attr in keep),'Deformed attribute without an array index')
    made=forge_core.packets(data,desc,arrays,matrixSlots,keep)
    if made:return made
    vertices=[];indices=[];palette=[];lookup={};at=0;packetCount=0
    size=sum(1 if attr<=8 else arrays.layout(attr) if kind==1 else kind-1 for attr,kind in desc);same={}
    while at<len(data):
        op=data[at];at+=1
        if op==0:continue
        if op&7:raise Unsupported('Nonzero source vertex format slot')
        count=u16(data,at);at+=2;triangles=topology(op,count);remap=[]
        for _ in range(count):
            # The same bytes are the same vertex.
            raw=data[at:at+size]
            if raw in same:remap.append(same[raw]);at+=size;continue
            value={'position':[0,0,0],'normal':[0,0,1],'uv':[[0,0] for _ in range(3)],'color':[255]*4};selector=0;source={}
            for attr,kind in desc:
                if attr==0:selector=span(data,at,1)[0];at+=1;continue
                if attr<=8:at+=1;continue
                if kind==1:
                    n=arrays.layout(attr);decoded=arrays.decode(attr,span(data,at,n));at+=n
                else:
                    n=kind-1;index=int.from_bytes(span(data,at,n),'big');at+=n;decoded=arrays.fetch(attr,index);source[attr]=index
                if attr==9:value['position']=decoded
                elif attr==10:value['normal']=decoded
                elif attr==11:value['color']=decoded
                elif attr<=15:value['uv'][attr-13]=decoded
            need(selector%3==0 and selector//3<len(matrixSlots),'Invalid position matrix selector')
            sourceMatrix=matrixSlots[selector//3];need(sourceMatrix is not None,'Unresolved inherited matrix slot')
            if sourceMatrix not in palette:palette.append(sourceMatrix)
            need(len(palette)<=10,'Matrix slots exceed the source group')
            local=palette.index(sourceMatrix);value['bones']=[local,0,0,0];value['weights']=[255,0,0,0]
            uv=[x for pair in value['uv'] for x in pair]
            key=VERTEX.pack(*value['position'],*value['normal'],*uv,*value['color'],local*3,0,0,0,255,0,0,0)
            # Equal in the file, but the game moves each array element on its own.
            if keep:value['source']=tuple(source[attr] for attr in keep);key+=struct.pack('<%dH'%len(keep),*value['source'])
            if key not in lookup:lookup[key]=len(vertices);vertices.append(value)
            remap.append(lookup[key]);same[raw]=lookup[key]
        indices.extend(remap[i] for triangle in triangles for i in triangle);packetCount+=1
        # One source group may exceed one native chunk; bounded_batches splits it.
        need(len(vertices)<=1<<20 and len(indices)<=3<<20,'Native mesh chunk exceeds bounds')
    return vertices,indices,palette,packetCount

def bounded_batches(vertices, indices, palette, max_vertices=65535, max_indices=65535):
    """Split one batch into native chunks inside the 16-bit bounds, keeping triangle order."""
    if len(vertices) <= max_vertices and len(indices) <= max_indices:
        yield vertices, indices, palette
        return
    need(len(indices) % 3 == 0, 'Incomplete native triangle')
    vertices = list(vertices)
    remap, points, triangles = {}, [], []
    for start in range(0, len(indices), 3):
        triangle = indices[start:start+3]
        fresh = len({i for i in triangle if i not in remap})
        if triangles and (len(triangles) + 3 > max_indices - max_indices % 3 or len(points) + fresh > max_vertices):
            yield points, triangles, palette
            remap, points, triangles = {}, [], []
        for index in triangle:
            if index not in remap:
                remap[index] = len(points)
                points.append(vertices[index])
            triangles.append(remap[index])
    if triangles:
        yield points, triangles, palette

def palette_batches(groups, limit=PALETTE):
    """Cut a shape into pieces of at most `limit` draw matrices.

    groups: (source group, vertices, indices, palette) in source order. J3D cut
    its shapes for the ten matrix slots of the GX; a piece here goes on past the
    end of a group while its matrices fit, so a skinned model needs about half
    the draws. Triangles keep the source order (a blended shape shows it) and
    every vertex its draw matrix. Yields the same rows as `groups`, each under
    the source group of its first triangle.
    """
    if len(groups) == 1 and len(groups[0][3]) <= limit:
        yield groups[0]
        return
    before = []
    def piece(first, corners, matrices):
        # A matrix the piece before also has keeps its place where it can: the
        # renderer finds its rows in the registers already.
        nonlocal before
        kept = [m if m in matrices else None for m in before[:len(matrices)]]
        kept += [None] * (len(matrices) - len(kept))
        fresh = iter([m for m in matrices if m not in kept])
        before = [next(fresh) if m is None else m for m in kept]
        slots = {matrix: slot for slot, matrix in enumerate(before)}
        lookup, points, triangles, same = {}, [], [], {}
        for vertex, matrix in corners:
            if id(vertex) in same: # one of its group, and so with the same matrix
                triangles.append(same[id(vertex)])
                continue
            # Equal vertices of two groups become one, by the same bytes as in
            # `packets`.
            source = vertex.get('source', ())
            key = VERTEX.pack(*vertex['position'], *vertex['normal'], *(x for pair in vertex['uv'] for x in pair),
                              *vertex['color'], slots[matrix]*3,0,0,0, 255,0,0,0) + struct.pack('<%dH' % len(source), *source)
            if key not in lookup:
                lookup[key] = len(points)
                points.append(dict(vertex, bones=[slots[matrix],0,0,0]))
            triangles.append(lookup[key])
            same[id(vertex)] = lookup[key]
        return first, points, triangles, before
    first, corners, matrices = None, [], {}
    for group, vertices, indices, palette in groups:
        need(len(indices) % 3 == 0, 'Incomplete native triangle')
        vertices = list(vertices) # each once: `same` tells them by who they are
        for start in range(0, len(indices), 3):
            triangle = [(vertices[index], palette[vertices[index]['bones'][0]]) for index in indices[start:start+3]]
            wanted = matrices if all(matrix in matrices for _, matrix in triangle) else matrices | dict.fromkeys(matrix for _, matrix in triangle)
            if len(wanted) > limit:
                yield piece(first, corners, matrices)
                corners, wanted = [], dict.fromkeys(matrix for _, matrix in triangle)
            if not corners:first = group
            matrices = wanted
            corners += triangle
    yield piece(first, corners, matrices)

def set_apart(vertices,indices,palette,alphas):
    """[(alpha or None, vertices, indices, palette)]: the triangles with one of
    these alphas in all three vertices, each alpha a piece, and the rest."""
    if not alphas:return [(None,vertices,indices,palette)]
    pieces=[]
    for alpha,own in sorted(one_alpha(vertices,indices,alphas).items(),key=lambda x:-1 if x[0] is None else x[0]):
        place={index:n for n,index in enumerate(dict.fromkeys(own))}
        pieces.append((alpha,vertices.pick(place) if type(vertices) is Points else [vertices[index] for index in place],[place[index] for index in own],palette))
    return pieces

def normal_coordinate_shapes(blocks):
    """Shapes whose material makes a texture coordinate from the normal."""
    if not {'INF1','MAT3'}<=blocks.keys():return set()
    from j3d_material_source import Tables
    from j3d_native_model import hierarchy
    tables=Tables(blocks['MAT3']);shapes=set()
    for _,material,shape in hierarchy(blocks)['entries']:
        record=tables.get(12,u16(tables.get(16,material,2),0),332)
        count=0 if record[3]==255 else tables.get(52,record[3],1)[0]
        generators=[u16(record,40+2*n) for n in range(count)]
        if any(index!=65535 and tables.get(56,index,4)[1]==1 for index in generators):shapes.add(shape)
    return shapes

def one_alpha(vertices,indices,asked=range(256)):
    """{alpha: indices} of the triangles whose three vertices have that alpha,
    one of those asked for; the others under None."""
    found={};of=forge_core.alphas(vertices)
    if len(set(of))==1: # most of them: one alpha in all
        return {of[0] if of[0] in asked else None:list(indices)} if len(indices) else found
    for start in range(0,len(indices),3):
        triangle=indices[start:start+3];alpha,*others={of[i] for i in triangle}
        found.setdefault(None if others or alpha not in asked else alpha,[]).extend(triangle)
    return found

def unlit(data,material,at):
    """[(vertices, indices)] of a material that takes a channel, its colour (at
    12 of its record) or its alpha (at 14), from the vertices, unlit; else nothing."""
    from j3d_material_source import Tables
    from j3d_native_model import hierarchy
    blocks=sections(data);tables=Tables(blocks['MAT3']);record=tables.get(12,u16(tables.get(16,material,2),0),332);channel=u16(record,at)
    if record[2]==255 or not tables.get(36,record[2],1)[0] or channel==65535 or tables.get(40,channel,8)[:2]!=bytes((0,1)):return []
    arrays=Arrays(blocks['VTX1']);block=blocks['SHP1'];init,remap,descBase,display,drawInit=[u32(block,x) for x in (12,16,24,32,40)];found=[]
    for _,user,shape in hierarchy(blocks)['entries']:
        if user!=material:continue
        record=init+u16(block,remap+shape*2)*40;desc=descriptor(block,descBase+u16(block,record+4),arrays)
        if not any(attr==11 for attr,_ in desc):return []
        for group in range(u16(block,record+2)):
            d=drawInit+(u16(block,record+8)+group)*8
            found.append(packets(span(block,display+u32(block,d+4),u32(block,d)),desc,arrays,[0]*10)[:2])
    return found

@lru_cache(maxsize=256)
def vertex_alphas(data,material):
    """{alpha: number of indices} as one_alpha, for a material that takes its
    alpha from the vertices, unlit; else nothing. Such an alpha is a constant,
    which leaves that input to the fog."""
    found={}
    for group in unlit(data,material,14):
        for alpha,indices in one_alpha(*group).items():found[alpha]=found.get(alpha,0)+len(indices)
    return found

@lru_cache(maxsize=256)
def vertex_colours(data,material):
    """The colours, without their alpha, of the vertices of a material that takes
    its own from them, unlit; else nothing. One alone is a constant too."""
    return {colour for vertices,_ in unlit(data,material,12) for colour in (zip(*map(vertices.channel,range(3))) if type(vertices) is Points else
        (tuple(vertex['color'][:3]) for vertex in vertices))}

@lru_cache(maxsize=4)
def programs(data):
    """{shape: receipt row} of the programs the bank gets (compile_native_assets.build_model)."""
    from j3d_native_materials import convert as materials
    from j3d_native_model import hierarchy
    _,made=materials(data,allow_normalized_arithmetic=True,preserve_color_parameters=True,allow_native_temporaries=True,allow_multipass=True)
    rows={row['id']-1:row for row in made['materials']}
    return {shape:rows[material] for _,material,shape in hierarchy(sections(data))['entries']}

def layered_shapes(data):
    """Shapes blended in several passes (j3d_native_materials, the direct and
    the intermediate route). Where such a piece covers itself on the screen its
    passes mix, while GX finishes one triangle before the next: it must not
    grow. Passes at equal depth (route 'equal') are exact in any piece."""
    blocks=sections(data)
    if not {'INF1','MAT3'}<=blocks.keys() or sum_of(data) in DEPTH_FIRST:return frozenset()
    return frozenset(shape for shape,row in programs(data).items() if row.get('route'))

def alone(data,shape,groups):
    """The vertex alphas whose triangles have a program, and so a piece, of
    their own (j3d_native_materials.fog_in_parts). groups: as palette_batches."""
    found={}
    for _,vertices,indices,_ in groups:
        for alpha,own in one_alpha(vertices,indices).items():found[alpha]=found.get(alpha,0)+len(own)
    # The programs are asked for only where they can matter.
    if len(found)<2 or not any(n>=ALONE for alpha,n in found.items() if alpha is not None) or not {'INF1','MAT3'}<=sections(data).keys():return set()
    return {p['vertex_alpha'] for p in programs(data).get(shape,{}).get('passes',[]) if 'vertex_alpha' in p}

def alpha_as_colour(data,shape,groups):
    """Whether the program of this shape reads the alpha of its vertices as
    their colour (j3d_native_materials.fog_in_one_draw). groups: as alone."""
    # Asked for only where it can matter, as in alone.
    if len(set().union(*(forge_core.alphas(vertices) for _,vertices,_,_ in groups)))<2 or not {'INF1','MAT3'}<=sections(data).keys():return False
    return programs(data).get(shape,{}).get('alpha_as_colour',False)

def convert(data,keep=(),layered=None,near=None,packed=True):
    """keep: attributes the game rewrites while it runs (native_deform_map.moved).
    The manifest's vertex_sources then names every vertex's element of each.
    layered: the shapes layered_shapes names, given by whom it asks itself;
    then no triangles are set apart by their alpha either.
    near: called with the finished meshes, to bring far texture places back
    (native_far_places.near); it knows the programs and the images.
    packed: False where only the meshes and what is told of them are wanted.
    What it returns is for reading: who asks again gets the same."""
    from native_indirect import deriving
    asked=bytes(data),tuple(keep),layered if layered is None else tuple(layered),deriving()
    return finished(*asked,packed) if near is None else finish(*asked,packed,near)

@lru_cache(maxsize=2)
def finished(*asked):return finish(*asked)

@lru_cache(maxsize=2)
def shaped(data,keep,layered,deriving):
    """The meshes of convert as they are before `near`, and what it tells of them."""
    from native_refraction_mesh import refine,bend,bent_sources
    blocks=sections(data);arrays=Arrays(blocks['VTX1']);shape=blocks['SHP1'];draw=blocks['DRW1'];bent=bent_sources(data)
    nDraw=u16(draw,8);need(nDraw>0,'No draw matrices')
    flags=span(draw,u32(draw,12),nDraw);indices=span(draw,u32(draw,16),nDraw*2);jointCount=u16(blocks['JNT1'],8)
    envelopeCount=u16(blocks['EVP1'],8) if 'EVP1' in blocks else 0;drawMap=[]
    for i,flag in enumerate(flags):
        index=u16(indices,2*i);need(flag in (0,1) and index<(envelopeCount if flag else jointCount),'Draw matrix pose reference')
        drawMap.append({'weighted_envelope':bool(flag),'pose_index':index})
    nShape=u16(shape,8);need(0<nShape<=4096,'Shape count bound')
    init,remap,descBase,mtxTable,display,mtxInit,drawInit=[u32(shape,x) for x in [12,16,24,28,32,36,40]]
    environment=normal_coordinate_shapes(blocks)
    meshes=[];bindings=[];empty=[];totalPackets=0;totalGroups=0;totalDisplayBytes=0;totalVertices=0
    for sourceShape in range(nShape):
        index=u16(shape,remap+sourceShape*2);need(index<nShape,'Shape remap bound');record=init+index*40
        mode=span(shape,record,1)[0]
        # Modes 1/2 (billboard, Y billboard) are single-matrix shapes whose
        # draw matrix J3DMtxBuffer::calcBBoardMtx already turns to the camera.
        if mode not in (0,1,2,3):raise Unsupported(f'Shape {sourceShape}: source matrix mode {mode}')
        groups=u16(shape,record+2);totalGroups+=groups;need(0<groups<=4096 and totalGroups<=4096,'Matrix group count/work bound');desc=descriptor(shape,descBase+u16(shape,record+4),arrays)
        matrixFirst,drawFirst=u16(shape,record+6),u16(shape,record+8);slots=[None]*10;filled=[]
        for group in range(groups):
            m=mtxInit+(matrixFirst+group)*8;use,count,first=u16(shape,m),u16(shape,m+2),u32(shape,m+4)
            if mode in (0,1,2):slots[0]=use
            else:
                need(1<=count<=10,'Source matrix group count')
                for slot in range(count):
                    value=u16(shape,mtxTable+2*(first+slot))
                    if value!=65535:slots[slot]=value
            d=drawInit+(drawFirst+group)*8;size,offset=u32(shape,d),u32(shape,d+4)
            totalDisplayBytes+=size;need(totalDisplayBytes<=128<<20,'Repeated geometry work bound')
            try:v,ix,palette,packetCount=packets(span(shape,display+offset,size),desc,arrays,slots,bent.get(sourceShape,keep))
            except (ValueError,struct.error) as error:raise type(error)(f'Shape {sourceShape} group {group}: {error}') from error
            need(all(i<nDraw for i in palette),'Position matrix outside DRW1')
            totalPackets+=packetCount
            if not ix:empty.append({'shape':sourceShape,'group':group,'reason':'empty source geometry'});continue
            totalVertices+=len(v);need(totalVertices<=512000,'Converted native vertex work bound')
            filled.append((group,v,ix,palette))
        # A turned billboard keeps the normal matrices J3DCalcBBoardMtx implies
        # (J3DModel::copyNativePalette), and a coordinate made from the normal
        # takes the game's own (I-PICA-43): no more matrices than have room for
        # them. Such a shape is not joined across its groups either: in models
        # without post matrices all of a group gets the last matrix it loads.
        # Nor is one of layered_shapes, asked only where there is something to join.
        apart=sourceShape in environment or \
            (len(filled)>1 or any(len(group[3])>WITH_NORMALS for group in filled)) and sourceShape in (layered_shapes(bytes(data)) if layered is None else layered)
        limit=WITH_NORMALS if mode in (1,2) or apart else PALETTE
        runs=[[group] for group in filled] if apart else [filled] if filled else []
        coloured=layered is None and any(attr==11 for attr,_ in desc);carried=coloured and alpha_as_colour(bytes(data),sourceShape,filled)
        if carried:
            for n,(group,points,*rest) in enumerate(filled):
                if type(points) is Points:filled[n]=(group,points.grey(),*rest)
                else:
                    for v in points:v['color']=[v['color'][3]]*4
        own=alone(bytes(data),sourceShape,filled) if coloured else ()
        pieces=((group,alpha,*chunk) for run in runs for group,*piece in palette_batches(run,limit) for alpha,*half in set_apart(*piece,own) for chunk in bounded_batches(*half))
        for part,(group,alpha,points,triangles,matrices) in enumerate(pieces):
            identifier=len(meshes)+1;need(identifier<=MAX_MODEL_PARTS,f'Native pack exceeds {MAX_MODEL_PARTS} mesh chunks')
            points=Points.of(points)
            meshes.append({'id':identifier,'vertices':points,'indices':array('H',triangles) if type(points) is Points else triangles})
            # source_group: of the piece's first triangle.
            bindings.append({'mesh':identifier,'source_shape':sourceShape,'source_group':group,
                             'source_mode':mode,'vertex_color':any(attr==11 for attr,_ in desc),
                             'palette_batch':part,'draw_matrix_palette':matrices,**({} if alpha is None else {'vertex_alpha':alpha}),**({'alpha_as_colour':True} if carried else {})})
    need(meshes,'No triangle geometry')
    from native_cursor import yellow,track
    cursor=yellow(data)
    if cursor:
        tracks=track(blocks['TEX1'],meshes,bindings)
        for mesh in meshes:
            mesh['vertices']=list(mesh['vertices'])
            for v in mesh['vertices']:
                need(0<=v['uv'][0][1]<=1,'Cursor UV outside source extent')
                v['uv'][0][1]*=.75
    import native_barrier
    if native_barrier.barrier(data):native_barrier.prepare(meshes,bindings)
    refine(data,meshes,bindings)
    bend(data,blocks.get('TEX1'),arrays,meshes,bindings)
    from native_water import samples
    if not cursor:tracks=samples(data,blocks.get('TEX1'),meshes,bindings)
    return meshes,arrays,tracks,{'source_blocks':list(blocks),'shape_count':nShape,'source_packets':totalPackets,'meshes':bindings,'empty_groups':empty,'draw_matrices':drawMap}

def finish(data,keep,layered,deriving,pack,near=None):
    meshes,arrays,tracks,facts=shaped(data,keep,layered,deriving)
    # These change which vertices a mesh has, not the vertices.
    meshes=[dict(mesh) for mesh in meshes]
    if near:near(meshes)
    if keep:
        need(not tracks,'Motion track on a deformed model')
        for mesh in meshes:
            for v in mesh['vertices']:
                # No step above may have moved, added or split a vertex.
                need(all(v[{9:'position',10:'normal'}[attr]]==arrays.fetch(attr,i) for attr,i in zip(keep,v['source'],strict=True)),'Deformed vertex away from its source')
        vertex_sources={mesh['id']:[v['source'] for v in mesh['vertices']] for mesh in meshes}
        for mesh in meshes:mesh['vertices']=[{k:x for k,x in v.items() if k!='source'} for v in mesh['vertices']]
    document={'schema':'dusklight-native-mesh/1','meshes':meshes}
    packed=compile_pack(document,tracks=tracks) if pack else b''
    manifest={'schema':'j3d-native-geometry/1','source_sha256':sum_of(data),'source_blocks':facts['source_blocks'],
              'geometry_attribute_streams_complete':True,'rendering_ready':False,'materials_converted':False,'textures_converted':False,'animations_converted':False,'texgen_converted':False,
              **{k:v for k,v in facts.items() if k!='source_blocks'},
              'native_pack_sha256':hashlib.sha256(packed).hexdigest(),'native_pack_bytes':len(packed),
              'limits':'Geometry only. Pose bindings require native animation integration; material assignment, texgen, lighting and visual equivalence are unverified.'}
    if keep:manifest['vertex_sources']=vertex_sources
    return document,packed,manifest

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('input',type=Path);parser.add_argument('--output-prefix',type=Path,required=True);args=parser.parse_args()
    with args.input.open('rb') as stream:
        before=os.fstat(stream.fileno());data=stream.read((64<<20)+1);after=os.fstat(stream.fileno())
    need((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'Source changed during read')
    document,packed,manifest=convert(data)
    from run_azahar_smoke import card_private_parent
    outputs=[(args.output_prefix.with_suffix('.dnp'),packed),(args.output_prefix.with_suffix('.native.json'),(json.dumps(document,separators=(',',':'))+'\n').encode()),
             (args.output_prefix.with_suffix('.receipt.json'),(json.dumps(manifest,indent=2)+'\n').encode())]
    created=[]
    try:
        for path,payload in outputs:
            with card_private_parent(path,create=True) as (parent,name,actual):
                pinned=os.dup(parent)
                try:fd=os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=parent)
                except BaseException:os.close(pinned);raise
                info=os.fstat(fd);created.append((pinned,name,info.st_dev,info.st_ino))
                with os.fdopen(fd,'wb') as stream:
                    need(stream.write(payload)==len(payload),'Short native output write');stream.flush();os.fsync(stream.fileno())
    except BaseException:
        for parent,name,device,inode in created:
            try:
                info=os.stat(name,dir_fd=parent,follow_symlinks=False)
                if (info.st_dev,info.st_ino)==(device,inode):os.unlink(name,dir_fd=parent)
            except FileNotFoundError:pass
        raise
    finally:
        for parent,_,_,_ in created:os.close(parent)
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':main()
