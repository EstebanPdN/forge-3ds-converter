#!/usr/bin/env python3
"""Prepare native vegetation from the owner's disc and the port's plant tables."""
import argparse
import json
import re
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256

from j3d_native_geometry import topology
from j3d_native_textures import build_decoder,native_rows
from list_stage_spawns import read_fst,rarc_files,yaz0
from native_mesh_pack import compile_pack
from native_texture_pack import compile_images

ROOT=Path(__file__).resolve().parents[2]


def arrays(source,name,width):
    text=source.split(' '+name+'[',1)[1].split('{',1)[1].split('};',1)[0]
    raw=bytes(int(v,16) for v in re.findall('0x([0-9a-fA-F]{2})',text))
    return [list(row) for row in struct.iter_unpack('>'+width,raw)]


def geometry(raw,positions,colors,uv,normals):
    ids={};indices=[];vertices=[];offset=0
    while offset<len(raw):
        op=raw[offset];offset+=1
        if not op:continue
        count=struct.unpack_from('>H',raw,offset)[0];offset+=2
        if not 0<count<=192:raise ValueError('Leaf primitive length')
        row=[]
        for n in range(count):
            key=struct.unpack_from('4B',raw,offset);offset+=4
            if key not in ids:
                p,normal,color,tex=key
                ids[key]=len(vertices)
                vertices.append(dict(position=positions[p],normal=normals[normal],
                                     color=colors[color],uv=[uv[tex],[0,0],[0,0]]))
            row.append(ids[key])
        for face in topology(op,count):
            indices.extend(row[i] for i in face)
    if not vertices or not indices:raise ValueError('Empty plant')
    return vertices,indices


def convert(iso):
    with iso.open('rb') as d:
        p,size=read_fst(d)['/RELS.arc'];d.seek(p)
        rel=yaz0(dict(rarc_files(yaz0(d.read(size))))['d_a_grass.rel'])
    source=(ROOT/'Source/src/d/actor/d_grass.inc').read_text()
    positions=arrays(source,'l_pos','3f')
    colors=arrays(source,'l_color','4B')
    uv=arrays(source,'l_texCoord','2f')
    if (len(positions),len(colors),len(uv))!=(80,5,20):raise ValueError('Grass input tables changed')
    meshes=[];counts=[]
    flower=(ROOT/'Source/src/d/actor/d_flower.inc').read_text()
    def tables(suffix):
        return [arrays(flower,'l_flower'+table+suffix,fmt) for table,fmt in
                [('Pos','3f'),('Color','4B'),('TexCoord','2f'),('Normal','3f')]]
    grass=(positions,colors,uv,[[0,1,0]])
    first,second=tables(''),tables('2')
    plants=[(0x8b00,192,grass),(0x8be0,192,grass),(0x8cc0,192,grass),
            (0x9d20,320,first),(0x9e80,192,first),(0xb7c0,288,second),
            (0xb900,192,second),(0xb9e0,288,second)]
    for i,(offset,size,table) in enumerate(plants):
        vertices,indices=geometry(rel[offset:offset+size],*table)
        mesh=dict(id=i+1,vertices=[],indices=[])
        for j in range(8):
            mesh['indices'].extend(len(mesh['vertices'])+k for k in indices)
            mesh['vertices'].extend(dict(v,bones=[j,0,0,0]) for v in vertices)
        meshes.append(mesh)
        counts.append((len(vertices),len(indices)//3))
    images=[]
    with TemporaryDirectory() as folder:
        tmp=Path(folder);decoder=tmp/'decoder'
        build_decoder(ROOT,decoder)
        textures=[(0x7680,32,32,5,2048),(0x7e80,32,32,5,2048),
                  (0x9060,64,64,14,2048),(0xa0a0,64,128,14,4096)]
        for i,(offset,w,h,fmt,size) in enumerate(textures):
            header=bytearray(32);header[0]=fmt;header[1]=2;header[6]=1
            struct.pack_into('>HH',header,2,w,h)
            header[20]=header[21]=header[24]=1
            struct.pack_into('>I',header,28,32)
            path=tmp/f'image{i}';out=tmp/f'native{i}'
            path.write_bytes(header+rel[offset:offset+size])
            subprocess.run([decoder,path,out],check=True)
            raw=out.read_bytes()
            if struct.unpack_from('<6I',raw)!=(0x31474d49,w,h,0,1,w*h*4):raise ValueError('Grass texture layout changed')
            images.append(dict(id=i+1,width=w,height=h,format='rgba8',levels=[native_rows(raw[24:],w,h,4)]))
    return compile_pack({'schema':'dusklight-native-mesh/1','meshes':meshes}),compile_images(images),counts


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    mesh,images,counts=convert(args.iso)
    args.output.mkdir(parents=True,exist_ok=True)
    for name,body in [('grass.dnp',mesh),('grass.dnt',images)]:
        target=args.output/name
        if target.exists() and target.read_bytes()==body:continue
        with target.open('xb') as f:f.write(body)
    print(json.dumps(dict(objects=counts,bytes=len(mesh)+len(images),mesh=sha256(mesh).hexdigest(),textures=sha256(images).hexdigest())))
