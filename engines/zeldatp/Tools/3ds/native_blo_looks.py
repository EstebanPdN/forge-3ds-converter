#!/usr/bin/env python3
"""The look bank of the disc's 2D screens (native/looks.dnl on the SD card).

Every BLO screen (SCRNblo2) on the disc carries its materials in a MAT1
block. J2DMaterialFactory turns each into a J2D material; j2dnative::
fromMaterial (J2DNative.cpp) reads that material's combiner into a
LookSource. This tool does the same offline, field by field, and adds the
programs J2DPictureEx, J2DTextBoxEx and J2DWindowEx make of a material at
run time (insert/remove/setBlackWhite rewrite its stages, orders and konst
selections, keeping its swap tables). Each program is converted by
native_look_bank.py (checked against the GX TEV reference) into
LOOK_BANK_FORMAT.md records; the bank holds the ones the built-in bank
(native_look_shapes.py) lacks.

  native_blo_looks.py --iso GAME.iso --output DIR [--report report.json]

Register values of a material may be animated at run time (BRK), signed
ones included, so every sign variant of the registers a program reads
before writing them is converted."""
from pathlib import Path
import argparse,json,struct,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent))
from list_stage_spawns import read_fst,rarc_files,yaz0
import native_look_bank as bank
import native_look_shapes as shapes

OUTPUT_NAME='looks.dnl'

def be16(d,at):return struct.unpack_from('>H',d,at)[0]
def be32(d,at):return struct.unpack_from('>I',d,at)[0]

# ---- J2DTevStage packing (J2DTevs.h): what a stage reads back ---------------
def packed_op(op,bias,scale,clamp,reg):
    """setTevColorOp/setTevAlphaOp, then getCOp/getCBias/... (fromMaterial)."""
    field=(op&1)<<2
    if op<=1:field|=(scale&3)<<4|(bias&3)
    else:field|=((op>>1)&3)<<4|3
    field|=(clamp&1)<<3|(reg&3)<<6
    b=field&3;s=(field>>4)&3;c=(field>>3)&1;r=(field>>6)&3
    o=(field>>2)&1 if b!=3 else ((field>>2)&1)+8+(((field&0x30)>>3))
    return [o,0 if o>=8 else b,0 if o>=8 else s,c,r]

def stage_from_info(info,swap=(0,0)):
    s=bank.new_stage()
    s['color']=[x&15 for x in info[1:5]]
    s['alpha']=[x&7 for x in info[10:14]]
    s['colorOp']=packed_op(*info[5:10]);s['alphaOp']=packed_op(*info[14:19])
    s['rasterSwap'],s['textureSwap']=swap[0]&3,swap[1]&3
    return s
DEFAULT_STAGE=bytes([4,10,15,15,0,0,0,0,1,0,5,7,7,0,0,0,0,1,0,0])
RASTER=[0,1,0,1,0,1,7,5,6]

def set_order(s,coord,texmap,chan):
    s['textureEnabled']=texmap<8;s['texture']=texmap if texmap<8 else 0;s['coordinate']=coord if coord<8 else 0
    s['raster']=RASTER[chan] if chan<9 else 7

def warpable(ind,info,stage,texgens,warps):
    """J2DNative.cpp warpOf: eight-bit samples, matrix 1..3, no wrap, add-
    previous, LOD or bump alpha, a textured stage, an indirect stage the
    block has, source coordinate and map in range, at most four warps."""
    which,fmt,_bias,mtx,wrap_s,wrap_t,prev,lod,alpha=info[:9]
    if fmt or wrap_s or wrap_t or prev or lod or alpha or not 1<=mtx<=3 or which>3 or which>=ind[1]:return False
    coord,texmap=ind[4+2*which],ind[5+2*which]
    scale_s,scale_t=ind[0x60+2*which],ind[0x61+2*which]
    return (stage['textureEnabled'] and stage['coordinate']<texgens and coord<texgens and texmap<8 and
            scale_s<=8 and scale_t<=8 and warps<4)

def materials(blo):
    """(index, LookSource, notes) of every material of a BLO screen."""
    if blo[:8]!=b'SCRNblo2':return
    at=0x20
    for _ in range(be32(blo,12)):
        tag,size=blo[at:at+4],be32(blo,at+4)
        if tag==b'MAT1':yield from mat1(blo[at:at+size])
        at+=size

def mat1(m):
    count=be16(m,8)
    off=[be32(m,0xc+4*i) for i in range(23)]
    init,ids,ind_at,ind_end=off[0],off[1],off[3],off[2]
    has_ind=off[3] and off[3]-off[2]>4
    color_chan_num,texgen_num=off[6],off[8]
    tev_order,tev_color,tev_kcolor,tev_stage_num,tev_stage,swap_mode,swap_table=off[13],off[14],off[15],off[16],off[17],off[18],off[19]
    for index in range(count):
        d=init+0xe8*be16(m,ids+2*index)
        def idx8(o):v=m[d+o];return None if v==0xff else v
        def idx16(o,i):v=be16(m,d+o+2*i);return None if v==0xffff else v
        src=bank.new_source()
        n=idx8(4);stage_num=m[tev_stage_num+n] if n is not None else 0xff
        textures=sum(1 for i in range(8) if idx16(0x38,i) is not None)
        counted=stage_num if n is not None else 0
        if counted!=textures and textures:counted=max(counted,textures)
        t=idx8(3);src['texgenCount']=m[texgen_num+t] if t is not None else 0
        c=idx8(2);src['channelCount']=m[color_chan_num+c] if c is not None else 0
        block=max(1,counted)
        warps=0
        for i in range(16):
            o=idx16(0x9a,i)
            info=m[tev_stage+20*o:tev_stage+20*o+20] if o is not None and i<block else DEFAULT_STAGE
            sw=idx16(0xba,i)
            swap=(m[swap_mode+4*sw],m[swap_mode+4*sw+1]) if sw is not None and i<block else (0,0)
            s=stage_from_info(info,swap)
            o=idx16(0x72,i)
            if o is not None and i<block:set_order(s,m[tev_order+4*o],m[tev_order+4*o+1],m[tev_order+4*o+2])
            else:set_order(s,0xff,0xff,0xff)
            kc=m[d+0x52+i] if i<block else 0;ka=m[d+0x62+i] if i<block else 0
            s['konstColor']=kc if kc!=0xff else 0;s['konstAlpha']=ka if ka!=0xff else 0
            if has_ind and m[ind_at+0x128*index]==1:
                ind=m[ind_at+0x128*index:ind_at+0x128*(index+1)]
                info=ind[0x68+12*i:0x68+12*i+12]
                flags=info[8]<<22|info[7]<<21|info[6]<<20|info[3]<<16|info[5]<<11|info[4]<<8|info[2]<<4|info[1]<<2|info[0]
                if flags&~0xf&~(1<<21) or (flags>>4)&7:
                    # A warp the native 2D draws per vertex (J2DNative.cpp
                    # warpOf) keeps the stage's combiner, without the bit.
                    if warpable(ind,info,s,src['texgenCount'],warps):warps+=1
                    else:s['indirect']=1
            src['stages'][i]=s
        for i in range(4):
            o=idx16(0x92,i)
            src['colors'][(i+1)%4 if i!=3 else 0]=list(struct.unpack_from('>4h',m,tev_color+8*o)) if o is not None else [0,0,0,0]
            o=idx16(0x4a,i)
            src['konst'][i]=list(m[tev_kcolor+4*o:tev_kcolor+4*o+4]) if o is not None else [255]*4
            o=idx16(0xda,i)
            src['swaps'][i]=list(m[swap_table+4*o:swap_table+4*o+4]) if o is not None else [0,1,2,3]
        src['colorValid']=src['konstValid']=src['swapValid']=15
        # J2DTevBlock1 reports one stage whatever the material says.
        src['stageCount']=1 if block<=1 else stage_num
        # Animated registers: every sign.
        src['maySigned']=0xe
        yield index,src

def programs(src):
    """The material and what the Ex panes make of it at run time."""
    yield 'material',src
    plain=bank.clone(src);plain['maySigned']=0
    for name,s in shapes.picture_ex_variants(plain):yield 'J2DPictureEx '+name,s
    for ramp in (0,1):yield f'J2DTextBoxEx ramp={ramp}',shapes.textbox_ex(plain,ramp)
    for ramp in (0,1):
        for opaque in (0,1):yield f'J2DWindowEx ramp={ramp} opaque_intensity={opaque}',shapes.window_ex(plain,ramp,opaque)

def screens(iso):
    """(archive path/name, BLO bytes) of every screen on the disc."""
    with open(iso,'rb') as disc:
        files=read_fst(disc)
        for path,(pos,length) in sorted(files.items()):
            if not path.endswith('.arc'):continue
            disc.seek(pos);raw=yaz0(disc.read(length))
            if raw[:4]!=b'RARC':continue
            for name,data in rarc_files(raw):
                if name.endswith('.blo'):yield f'{path}/{name}',yaz0(data)

def collect(iso):
    """{key: (name, LookSource, signed)} of every program the screens can make."""
    found={};materials_seen=0;no_key={}
    seen=set()
    for where,blo in screens(iso):
        for index,src in materials(blo):
            materials_seen+=1
            # Most materials of the screens are copies of a few: the first one
            # already gave every program (6737 materials, 334 of them different).
            same=repr(src)
            if same in seen:continue
            seen.add(same)
            for kind,program in programs(src):
                try:masks=bank.variants(program)
                except bank.NoKey as error:
                    no_key.setdefault(str(error),[]).append(f'{where} #{index} {kind}');continue
                for signed in masks:
                    key=bank.key_bytes(program,signed)
                    if key not in found:found[key]=(f'{where} #{index} {kind}',program,signed)
    return found,materials_seen,no_key

def build(iso,trials=24):
    builtin=shapes.builtin_keys()
    found,materials_seen,no_key=collect(iso)
    import random
    rng=random.Random(2028)
    entries=[];refused=[];shared=0
    for key,(name,src,signed) in sorted(found.items()):
        if key in builtin:shared+=1;continue
        try:entries.append(bank.lower(src,signed,rng,trials))
        except bank.Unsupported as error:refused.append(dict(name=name,signed=signed,reason=str(error),key=key.hex()))
    data=bank.encode(entries) if entries else None
    report=dict(materials=materials_seen,programs=len(found),builtin=shared,converted=len(entries),refused=refused,
                no_key={k:dict(count=len(v),examples=v[:5]) for k,v in no_key.items()},bytes=len(data) if data else 0)
    return data,report

def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--iso',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True,help='native asset folder (writes looks.dnl)')
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    started=time.time()
    data,report=build(args.iso)
    if data is None:raise SystemExit('no screen look to convert')
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/OUTPUT_NAME).write_bytes(data)
    if args.report:args.report.write_text(json.dumps(report,indent=1))
    print(f"{OUTPUT_NAME}: {report['materials']} materials, {report['programs']} programs, {report['builtin']} built in, "
          f"{report['converted']} converted, {len(report['refused'])} refused, "
          f"{sum(v['count'] for v in report['no_key'].values())} without a key, {report['bytes']} bytes, {time.time()-started:.0f} s")

if __name__=='__main__':main()
