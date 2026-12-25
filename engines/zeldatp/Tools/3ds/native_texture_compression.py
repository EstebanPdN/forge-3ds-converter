"""DEFAULT-OFF Mac asset experiment: native ETC with explicit byte-quality gates.

No runtime conversion and no automatic content admission. A bank hash and image
ID set are required; a native material audit must still precede game activation.
"""
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import zlib
from native_texture_pack import compile_images,extent,FORMATS,MAX_FILE

class ImageIntegrityError(ValueError):
    """The bank we just made cannot be read back unchanged."""


def images_from_pack(data):
    if not isinstance(data,bytes) or not 32<=len(data)<=MAX_FILE:raise ValueError('Native image bank extent')
    magic,version,size,count,table,tableBytes,checksum=struct.unpack('<8s6I',data[:32])
    if magic!=b'DUSKTX01' or version!=1 or size!=len(data) or not 1<=count<=64 or table!=32 or tableBytes!=count*32 or len(data)<32+tableBytes:raise ValueError('Native image bank header')
    if zlib.crc32(data[:28]+data[32:32+tableBytes])!=checksum:raise ImageIntegrityError('Native image directory CRC')
    images=[];names=list(FORMATS)
    for n in range(count):
        identifier,width,height,kind,levels,offset,size,checksum=struct.unpack_from('<8I',data,32+n*32)
        if kind>=len(names):raise ValueError('Native image format')
        sizes=extent(width,height,levels,names[kind])
        if sum(sizes)!=size or offset>len(data) or size>len(data)-offset:raise ValueError('Native image payload extent')
        payload=data[offset:offset+size]
        actual = zlib.crc32(payload)
        if actual != checksum:
            raise ImageIntegrityError(f'Native image payload CRC, image {identifier}, offset {offset}, '
                                      f'{size} bytes, expected {checksum:08x}, got {actual:08x}')
        chunks=[];at=0
        for size in sizes:chunks.append(payload[at:at+size]);at+=size
        images.append({'id':identifier,'width':width,'height':height,'format':names[kind],'levels':chunks})
    # Canonical rewrite also checks sorted IDs, overlaps, gaps, padding and
    # trailing bytes, rather than trusting mutually inconsistent directories.
    if compile_images(images)!=data:raise ValueError('Noncanonical native image pack')
    return images

def encode(images,encoder,scratch):
    """ETC1 of each image, ETC1A4 with alpha, and how far its colours are from the
    original's; None where four bits do not hold the alpha. One call for them
    all: a program started for each level was half the time of a conversion."""
    source,target=scratch/'images.native',scratch/'images.etc'
    source.write_bytes(b''.join(struct.pack('<4I',i['width'],i['height'],len(i['levels']),i['format']=='rgb565')+b''.join(i['levels']) for i in images))
    subprocess.run([str(encoder),'images',str(source),str(target)],check=True,capture_output=True,timeout=300)
    data=target.read_bytes();at=0;results=[]
    for image in images:
        kind,=struct.unpack_from('<I',data,at);at+=4
        if not kind:results.append(None);continue
        fmt=('etc1','etc1a4')[kind-1];levels=[];metrics=[]
        for n,size in enumerate(extent(image['width'],image['height'],len(image['levels']),fmt)):
            worst,squares=struct.unpack_from('<IQ',data,at);at+=12
            levels.append(data[at:at+size]);at+=size
            # Four bits hold this alpha as it is: every value is a multiple of 17.
            metrics.append({'max_rgb_error':worst,'rgb_mse':squares/((image['width']>>n)*(image['height']>>n)*3),'alpha_exact':True})
        results.append((fmt,levels,metrics))
    if at!=len(data):raise ValueError('ETC encoder output extent')
    return results

def compile_profile(data,encoder,scratch,allowed_ids,expected_sha256,*,max_rgb_error=24,max_rgb_mse=16):
    digest=hashlib.sha256(data).hexdigest()
    if digest!=expected_sha256:raise ValueError('Image admission bank hash mismatch')
    if type(max_rgb_error) is not int or not 0<=max_rgb_error<=255 or type(max_rgb_mse) not in (int,float) or not math.isfinite(max_rgb_mse) or not 0<=max_rgb_mse<=65535:raise ValueError('Compression quality policy')
    images=images_from_pack(data)
    if not isinstance(allowed_ids,set) or any(type(x) is not int for x in allowed_ids) or not allowed_ids.issubset({i['id'] for i in images}):raise ValueError('Unknown native image admission ID')
    admitted=[i for i in images if i['id'] in allowed_ids and i['format'] in ('rgba8','rgb565')]
    encoded=dict(zip((i['id'] for i in admitted),encode(admitted,encoder,scratch) if admitted else ()))
    compiled=[];rows=[]
    for image in images:
        output=image;identifier=image['id'];row={'id':identifier,'source_format':image['format'],'source_bytes':sum(map(len,image['levels'])),'status':'not_admitted'}
        if identifier in encoded:
            if encoded[identifier] is None:row['status']='retained_alpha_precision'
            else:
                fmt,levels,metrics=encoded[identifier]
                row['metrics']=metrics
                if all(m['max_rgb_error']<=max_rgb_error and m['rgb_mse']<=max_rgb_mse for m in metrics):
                    output={**image,'format':fmt,'levels':levels};row['status']='admitted_experiment'
                else:row['status']='retained_rgb_quality'
        compiled.append(output);row.update(native_format=output['format'],native_bytes=sum(map(len,output['levels'])));rows.append(row)
    packed=compile_images(compiled)
    return packed,{'source_sha256':digest,'native_sha256':hashlib.sha256(packed).hexdigest(),
        'encoder_sha256':hashlib.sha256(Path(encoder).read_bytes()).hexdigest() if any(encoded.values()) else None,
        'images':rows,'allowed_ids':sorted(allowed_ids),'max_rgb_error':max_rgb_error,'max_rgb_mse':max_rgb_mse,
        'image_storage_only':True,'experimental':True,'default_enabled':False,'material_roles_validated':False,'rendering_ready':False,
        'scope':'Stored-texel alpha exact and explicit RGB error bounds. No filtering, source material comparison, rendering, physical or performance acceptance.'}

def build_encoder(root,upstream,output):
    # Only rg_etc1.cpp/header are compiled in (etc1_blocks.hpp), under their embedded zlib notice.
    # tex3ds application code is not copied, linked or included in the game.
    sources=[root/'Tools/3ds/texture_lab_etc_host.cpp',root/'Tools/3ds/etc1_blocks.hpp',upstream/'source/rg_etc1.cpp',upstream/'include/rg_etc1.h']
    command=['clang++','-std=c++17','-O3','-DNDEBUG','-I'+str(upstream/'include'),'-I'+str(upstream/'source'),str(sources[0]),'-o',str(output)]
    result=subprocess.run(command,text=True,capture_output=True,timeout=90);output.with_suffix('.build.log').write_text(result.stdout+result.stderr);result.check_returncode()
    output.with_suffix('.build.json').write_text(json.dumps({'command':command,'source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        'binary_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'license':'rg_etc1 zlib notice in the pinned upstream header'},indent=2)+'\n')
