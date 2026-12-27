#!/usr/bin/env python3
"""Mac-only TEX1 image preparation. Samplers/materials/texgen remain separate."""
from array import array
import hashlib
from itertools import chain
import os
from pathlib import Path
import struct
import subprocess
import forge_core
from forge_core import sum_of
from j3d_native_geometry import sections,span,u16,u32,need,Unsupported
from native_phase_atlas import sun_source,bake
from native_texture_pack import compile_images,extent,MAX_FILE

BLOCKS={0:(8,8,32),1:(8,4,32),2:(8,4,32),3:(4,4,32),4:(4,4,32),5:(4,4,32),6:(4,4,64),8:(8,8,32),9:(8,4,32),10:(4,4,32),14:(8,8,32)}

def archive_key(name):
    # JKRArchive::CArcName lowercases source bytes before archive lookup.
    # ASCII casing is explicit; Unicode casefold would merge unrelated names.
    return ''.join(chr(ord(c)+32) if 'A'<=c<='Z' else c for c in name)

def tex1_names(data):
    """(slot, name, header offset, TEX1 block) of every texture, in slot order."""
    block = sections(data).get('TEX1')
    if block is None:
        return []
    count, base, names = u16(block, 8), u32(block, 12), u32(block, 16)
    if not count or not names:
        return []
    out = []
    for slot in range(count):
        at = names + u16(block, names + 4 + slot * 4 + 2)
        raw = block[at:at + 512]
        out.append((slot, raw[:raw.index(b'\0')].decode('shift_jis', 'backslashreplace'), base + slot * 32, block))
    return out

def source_images(data,external_images=None):
    """(index, BTI, facts) of each image, the ones of the castle's barrier and of the portals already made into what
    their programs read."""
    import native_barrier,native_portal
    walls=native_barrier.castle(data);circuits=native_portal.portal(data);images=stored_images(data,external_images)
    yield from native_barrier.castle_images(walls,list(images)) if walls else native_portal.portal_images(circuits,images) if circuits else images

def indexes_inside(payload,kind,colors):
    """Whether every index of an image, its padding too, is one of its palette's. Quick: where it
    is not so, stored_images looks at the pixels one by one."""
    if kind==8:return colors>15 or max(payload.translate(bytes(max(n>>4,n&15) for n in range(256))))<colors
    if kind==9:return colors>255 or max(payload)<colors
    return colors>16383 or max(n&16383 for n, in struct.iter_unpack('>H',payload))<colors

def stored_images(data,external_images=None):
    external={}
    if external_images is not None:
        need(isinstance(external_images,dict) and len(external_images)<=4096,'External resource table bound')
        for name,resource in external_images.items():
            need(isinstance(name,str) and 0<len(name)<=512 and archive_key(name) not in external,'Ambiguous/invalid external resource name')
            external[archive_key(name)]=resource
    block=sections(data).get('TEX1')
    need(block is not None,'Missing TEX1 block');span(block,0,20)
    count=u16(block,8);base=u32(block,12)
    need(count<=4096,'TEX1 texture header count')
    if not count:return # Valid source model with no texture resources.
    need(base>=20,'TEX1 texture header offset');span(block,base,count*32)
    for index in range(count):
        at=base+index*32;owner=block;minimum=base+count*32
        header=bytearray(span(owner,at,32));link={}
        if u32(header,28)==0:
            names=u32(block,16);label=f'index {index}'
            if names:
                need(names>=20 and u16(block,names)==count,'TEX1 name table count/offset')
                nameAt=names+u16(block,names+4+index*4+2)
                raw=span(block,nameAt,min(512,len(block)-nameAt));end=raw.find(b'\0');need(end>=0,'TEX1 name terminator')
                label=raw[:end].decode('shift_jis','backslashreplace')
            if archive_key(label) not in external:raise Unsupported('Named external texture requires native resource binding: '+label)
            resource=external[archive_key(label)]
            need(isinstance(resource,bytes) and 32<=len(resource)<=16<<20,'External texture resource extent')
            link={'external_name':label,'external_resource_sha256':hashlib.sha256(resource).hexdigest(),'external_placeholder_sha256':hashlib.sha256(header).hexdigest()}
            owner=resource;at=0;minimum=32;header=bytearray(resource[:32])
            need(u32(header,28)!=0,'Unresolved external texture resource')
        kind=header[0]
        if kind not in BLOCKS:raise Unsupported('Texture encoding '+str(kind))
        width,height=u16(header,2),u16(header,4);levels=header[24]
        need(0<width<=1024 and 0<height<=1024 and 1<=levels<=8,'TEX1 image/mip domain')
        bw,bh,bs=BLOCKS[kind];sizes=[((max(1,width>>n)+bw-1)//bw)*((max(1,height>>n)+bh-1)//bh)*bs for n in range(levels)]
        imageOffset=at+struct.unpack_from('>i',header,28)[0]
        need(imageOffset>=minimum,'Image overlaps source headers')
        payload=span(owner,imageOffset,sum(sizes));palette=b''
        if kind in (8,9,10):
            paletteOffset=at+struct.unpack_from('>i',header,12)[0]
            need(paletteOffset>=minimum,'Palette overlaps source headers')
            palette=span(owner,paletteOffset,2*u16(header,10))
            colors=u16(header,10);cursor=0
            # A missing palette entry is an invalid asset, never a successful
            # transparent fallback inherited from the diagnostic decoder.
            for level,size in () if indexes_inside(payload,kind,colors) else enumerate(sizes):
                w,h=max(1,width>>level),max(1,height>>level);wide=(w+bw-1)//bw
                for y in range(h):
                    for x in range(w):
                        cell=cursor+((y//bh)*wide+x//bw)*bs
                        pixel=(y%bh)*bw+x%bw
                        value=(payload[cell+pixel//2]>>(4 if pixel%2==0 else 0))&15 if kind==8 else payload[cell+pixel] if kind==9 else u16(payload,cell+pixel*2)&16383
                        need(value<colors,'Selected palette index outside declared entries')
                cursor+=size
        struct.pack_into('>I',header,12,32 if palette else 0)
        struct.pack_into('>I',header,28,32+len(palette))
        yield index,bytes(header)+palette+payload,{**link,'source_format':kind,'width':width,'height':height,'mip_levels':levels,
            'source_mip_bytes':sum(sizes),'source_header_sha256':hashlib.sha256(span(owner,at,32)).hexdigest(),
            'source_sampler_bytes_hex':span(owner,at+6,2).hex()+span(owner,at+16,12).hex()}

def native_rows(payload,width,height,bpp):
    """Convert a source-row-ordered tile stream to native texture T once."""
    if width%8 or height%8 or bpp not in (1,2,4) or len(payload)!=width*height*bpp:
        raise ValueError('Invalid native tiled image')
    # The three Y bits in an 8x8 Morton tile occupy bits 1, 3 and 5: texels
    # move in pairs. Every tile's same pair at once, not one after another.
    row=width*8*bpp
    rows=array({1:'H',2:'I',4:'Q'}[bpp],b''.join(payload[at:at+row] for at in range(len(payload)-row,-1,-row)))
    result=array(rows.typecode,bytes(len(payload)))
    for pair in range(32):result[pair::32]=rows[pair^21::32]
    return result.tobytes()


def compact_texels(payload):
    """Preserve every alpha value across all mip levels. Input is tiled ABGR."""
    if not payload or len(payload)%4:raise ValueError('Invalid tiled ABGR extent')
    alpha,blue,green,red=(payload[n::4] for n in range(4))
    opaque=alpha==b'\xff'*len(alpha)
    if blue==green==red:
        if opaque:return 'l8',blue
        return 'la8',payload[::2]
    if not opaque:
        return 'rgba8',payload
    # Round to the closest normalized component, then pack in PICA order.
    b5=[(n*31+127)//255 for n in range(256)]
    g6=[(n*63+127)//255 for n in range(256)]
    either=lambda a,b:(int.from_bytes(a,'little')|int.from_bytes(b,'little')).to_bytes(len(a),'little')
    result=bytearray(len(payload)//2)
    result[::2]=either(blue.translate(bytes(b5)),green.translate(bytes(n<<5&255 for n in g6)))
    result[1::2]=either(red.translate(bytes(n<<3 for n in b5)),green.translate(bytes(n>>3 for n in g6)))
    return 'rgb565',bytes(result)

def texel(x,y,width):
    """Place of a texel in the decoder's output: 8x8 tiles in rows, Morton order inside."""
    return ((y>>3)*(width>>3)+(x>>3))*64+sum(((x>>b)&1)<<(2*b)|((y>>b)&1)<<(2*b+1) for b in range(3))

def decoded(bti,decoder,scratch,name):
    """One-level image as the decoder's tiled ABGR bytes."""
    made=forge_core.decoded(bti)
    if made:
        refused,width,height,levels,kind,raw=made
        if refused:raise Unsupported(f'Offline {name} decoder refused ({refused})')
        need((width,height,levels)==(u16(bti,2),u16(bti,4),1),'Native compiler intermediate contract')
        raw=bytes(24)+raw
    else:
        source,target=scratch/f'{name}.bti',scratch/f'{name}.native'
        with source.open('xb') as file:file.write(bti)
        result=subprocess.run([str(decoder),str(source),str(target)],text=True,capture_output=True,timeout=120)
        if result.returncode:raise Unsupported(f'Offline {name} decoder refused ({result.returncode})')
        raw=target.read_bytes();magic,width,height,kind,levels,size=struct.unpack('<6I',raw[:24])
        need(magic==0x31474d49 and (width,height,levels)==(u16(bti,2),u16(bti,4),1) and size==len(raw)-24,'Native compiler intermediate contract')
    if not kind&1:return raw[24:]
    out=bytearray()
    for (v,) in struct.iter_unpack('<H',raw[24:]):
        r,g,b=v>>11,(v>>5)&63,v&31;out+=bytes((255,b<<3|b>>2,g<<2|g>>4,r<<3|r>>2))
    return bytes(out)

def paired_bti(header,colour,grey,channel):
    """RGBA8 image with the colour of one decoded image and a channel of another in its alpha."""
    width,height=u16(header,2),u16(header,4);out=bytearray(header)
    for by in range(0,height,4):
        for bx in range(0,width,4):
            places=[texel(bx+n%4,by+n//4,width)*4 for n in range(16)]
            for at in places:out+=bytes((grey[at+3-channel],colour[at+3]))
            for at in places:out+=bytes((colour[at+2],colour[at+1]))
    return bytes(out)

def paired_images(data,external_images,pairs,decoder,scratch):
    """The images native_image_pairs.py makes of two, as source_images yields them."""
    if not pairs:return
    from native_image_pairs import header_of,headers
    rows=headers(data);wanted={n for pair in pairs for n in (pair['colour'],pair['alpha'])}
    texels={n:decoded(bti,decoder,scratch,f'pair-{n:04}') for n,bti,_ in source_images(data,external_images) if n in wanted}
    for pair in pairs:
        bti=paired_bti(header_of(pair,rows),texels[pair['colour']],texels[pair['alpha']],pair['channel'])
        yield pair['image'],bti,{'source_format':6,'width':u16(bti,2),'height':u16(bti,4),'mip_levels':1,'paired':[pair['colour'],pair['alpha'],pair['channel']]}

def convert(data,decoder,scratch,external_images=None,*,compact=False,world_levels=None,pairs=(),unread=(),gate=None):
    """All image storage must convert; refuses the whole bank on any failure.

    pairs, unread: 'image_pairs' and 'unread_images' of j3d_native_materials.convert:
    images made of two (native_image_pairs.py) and the ones nobody reads since.

    world_levels: {image index: (alpha reference or None, levels read, way)} from
    j3d_native_world_mips.requests; those images get the GX build's generated
    world mip levels where it would make them.

    gate: (worst error of a texel, mean of their squares), with which an image may be stored as
    ETC1 or ETC1A4 (native_texture_compression.py). The library then does it here, all in memory,
    and 'etc_images' says what became of each; without it that is for the caller, afterwards."""
    images=[];rows=[];nativeBytes=32;asked=[]
    from native_cursor import yellow,prepare_mask
    cursor=yellow(data)
    from native_water import scene_copy_image
    scene=scene_copy_image(data)
    import native_barrier
    wall=native_barrier.barrier(data)
    sun=sun_source(data);base=None
    for index,bti,metadata in chain(source_images(data,external_images),paired_images(data,external_images,pairs,decoder,scratch)):
        if index>=64:raise Unsupported('TEX1 bank exceeds 64 native resident image slots')
        if index in unread:continue
        if cursor and index==0:
            bti=prepare_mask(bti)
            metadata=dict(metadata,height=128,original_height=96)
        if index==scene:
            # Allocate a distinct native target. The renderer fills it from
            # the current frame before sampling, never using fbtex_dummy.
            payload=bytes(256*512*4)
            images.append(dict(id=index+1,width=256,height=512,format='rgba8',levels=[payload]))
            rows.append({'id':index+1,**metadata,'native_format':'rgba8','scene_copy':True,
                         'native_mip_bytes':len(payload),'native_sha256':hashlib.sha256(payload).hexdigest()})
            nativeBytes+=32+len(payload)
            continue
        if wall and index==0:mask=bti
        if wall and index==1:
            payload=bytes(native_rows(native_barrier.bake(mask,bti),256,1024,2))
            nativeBytes+=32+len(payload)
            images.append(dict(id=2,width=256,height=1024,format='la8',levels=[payload]))
            rows.append({'id':2,**metadata,'native_format':'la8','phase_count':16,
                         'native_mip_bytes':len(payload),'native_sha256':hashlib.sha256(payload).hexdigest()})
            continue
        if sun and index==0:base=bti
        if sun and index==1:
            payload=native_rows(bake(base,bti),1024,1024,1)
            nativeBytes+=32+len(payload)
            images.append(dict(id=2,width=1024,height=1024,format='l8',levels=[payload]))
            rows.append({'id':2,**metadata,'native_format':'l8','phase_count':64,
                         'native_mip_bytes':len(payload),'native_sha256':hashlib.sha256(payload).hexdigest()})
            continue
        # Do not drop small mip tails, pad logical dimensions, or silently
        # rebase UVs. These require a future explicitly converted material.
        # Non-power-of-two images (GX clamps them, single level) are
        # resampled by the decoder to the nearest power of two by ratio
        # (compile_native_texture.cpp uses the same rule).
        if any(x<8 or x&(x-1) for x in (metadata['width'],metadata['height'])):
            need(metadata['mip_levels']==1,'Non-power-of-two image with mip levels')
            def pad(x):
                up=max(8,1<<(x-1).bit_length());down=up//2
                return down if down>=8 and x*x<up*down else up
            metadata=dict(metadata,width=pad(metadata['width']),height=pad(metadata['height']),
                          original_width=metadata['width'],original_height=metadata['height'],resampled=True)
        sizes=extent(metadata['width'],metadata['height'],metadata['mip_levels'],'rgb565' if metadata['source_format']==4 else 'rgba8')
        nativeBytes+=32+sum(sizes)
        need(nativeBytes<=MAX_FILE,'Converted image bank exceeds 64 MiB')
        request=(world_levels or {}).get(index)
        # The alpha of two images in one is another image, not what the alpha test cuts.
        if request and ('paired' in metadata or 'barrier' in metadata):request=(0,request[1],None)
        extra=[] if request is None or metadata.get('resampled') else ['-' if request[0] is None else str(request[0]),str(request[1]),*([request[2]] if request[2] else [])]
        # Its place in both lists, for when all are decoded.
        asked.append((index,len(images),bti,metadata,request,extra));images.append(None);rows.append(None)
    direct=gate and [forge_core.image(bti,request if extra else None,compact=compact and 'barrier' not in metadata,etc='barrier' not in metadata,
                                      worst=gate[0],squares=gate[1]) for _,_,bti,metadata,request,extra in asked]
    if gate and forge_core.ready() and all(direct):
        for (index,place,bti,metadata,request,extra),made in zip(asked,direct):
            if 'refused' in made:raise Unsupported(f"Offline image {index} decoder refused ({made['refused']})")
            width,height,levels=made['width'],made['height'],made['levels']
            need(width==metadata['width'] and height==metadata['height'],'Native compiler intermediate contract')
            need(levels==metadata['mip_levels'] or (extra and metadata['mip_levels']<levels<=8),'Native compiler intermediate levels')
            if levels>metadata['mip_levels']:
                metadata=dict(metadata,generated_levels=levels-metadata['mip_levels'],generated_alpha_reference=request[0],generated_way=request[2])
            if made['drawn']:metadata=dict(metadata,drawn_levels=True) # j3d_native_world_mips.drawn_sampler
            if made['empty']:metadata=dict(metadata,empty_first_level=True)
            sizes=extent(width,height,levels,made['format']);chunks=[];cursor=0
            need(sum(sizes)==len(made['payload']) and sum(extent(width,height,levels,made['before']))==made['before_bytes'],'Native compiler mip bytes')
            for size in sizes:chunks.append(made['payload'][cursor:cursor+size]);cursor+=size
            images[place]={'id':index+1,'width':width,'height':height,'format':made['format'],'levels':chunks}
            rows[place]={'id':index+1,**metadata,'native_levels':levels,'normalized_bti_sha256':hashlib.sha256(bti).hexdigest(),
                'native_format':made['before'],'native_mip_bytes':made['before_bytes'],'native_sha256':made['before_sha256']}
        status={index+1:made['status'] for (index,*_),made in zip(asked,direct)};asked=[]
        etc=[{'id':i['id'],'status':status.get(i['id'],'not_admitted'),'native_format':i['format'],'native_bytes':sum(map(len,i['levels']))} for i in images]
    else:etc=None
    if asked:
        # From their folder: its name may have what a list cannot tell.
        for index,_,bti,*_ in asked:
            with (scratch/f'image-{index:04}.bti').open('xb') as file:file.write(bti)
        (scratch/'images.list').write_text(''.join('\t'.join((f'image-{index:04}.bti',f'image-{index:04}.native',*extra))+'\n' for index,*_,extra in asked),newline='\n')
        result=subprocess.run([os.path.abspath(decoder),'list','images.list'],cwd=(scratch/'images.list').parent,text=True,capture_output=True,timeout=600)
        if result.returncode:raise Unsupported(f"Offline image {asked[int(result.stdout or 0)][0]} decoder refused ({result.returncode})")
    for index,place,bti,metadata,request,extra in asked:
        raw=(scratch/f'image-{index:04}.native').read_bytes();need(len(raw)>=24,'Native compiler intermediate header')
        magic,width,height,kind,levels,size=struct.unpack('<6I',raw[:24])
        need(magic==0x31474d49 and width==metadata['width'] and height==metadata['height'] and kind<=3 and size==len(raw)-24,'Native compiler intermediate contract')
        need(levels==metadata['mip_levels'] or (extra and metadata['mip_levels']<levels<=8),'Native compiler intermediate levels')
        if levels>metadata['mip_levels']:
            metadata=dict(metadata,generated_levels=levels-metadata['mip_levels'],generated_alpha_reference=request[0],generated_way=request[2])
        if kind&2:metadata=dict(metadata,drawn_levels=True) # j3d_native_world_mips.drawn_sampler
        fmt='rgb565' if kind&1 else 'rgba8';sizes=extent(width,height,levels,fmt);need(sum(sizes)==size,'Native compiler mip bytes')
        payload=raw[24:]
        # Drawn so that nothing shows up close (the alpha is a texel's first byte).
        if kind==2 and not any(payload[:sizes[0]:4]) and any(payload[sizes[0]::4]):metadata=dict(metadata,empty_first_level=True)
        if compact and fmt=='rgba8' and 'barrier' not in metadata: # whose colours are numbers of eight bits
            fmt,payload=compact_texels(payload)
            sizes=extent(width,height,levels,fmt)
            need(sum(sizes)==len(payload),'Compact mip size mismatch')
        chunks=[];cursor=0
        for level,size in enumerate(sizes):
            w,h=width>>level,height>>level
            chunks.append(native_rows(payload[cursor:cursor+size],w,h,size//(w*h)))
            cursor+=size
        payload=b''.join(chunks)
        images[place]={'id':index+1,'width':width,'height':height,'format':fmt,'levels':chunks}
        rows[place]={'id':index+1,**metadata,'native_levels':levels,'normalized_bti_sha256':hashlib.sha256(bti).hexdigest(),
            'native_format':fmt,'native_mip_bytes':sum(sizes),'native_sha256':hashlib.sha256(payload).hexdigest()}
    packed=compile_images(images) if images else None
    return packed,{'source_sha256':sum_of(data),'native_sha256':hashlib.sha256(packed).hexdigest() if packed else None,'images':rows,
        'native_image_pack_needed':bool(images),**({} if etc is None else {'etc_images':etc}),
        'image_storage_converted':True,'samplers_converted':False,'materials_converted':False,'texgen_converted':False,'rendering_ready':False,
        'scope':'Original bounded decoder reused only by the Mac asset compiler. Native output contains tiled images, never source texture headers or commands.'}

def build_decoder(root,output):
    command=['clang++','-std=c++20','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer',
        str(root/'Tools/3ds/compile_native_texture.cpp'),str(root/'Source/platforms/3ds/runtime/texture_gx.cpp'),'-o',str(output)]
    result=subprocess.run(command,text=True,capture_output=True,timeout=90)
    output.with_suffix('.build.log').write_text(result.stdout+result.stderr);result.check_returncode();return command
