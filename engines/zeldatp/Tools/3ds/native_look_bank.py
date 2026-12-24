#!/usr/bin/env python3
"""Native look banks: combiner programs of the 2D, effect and particle draws,
converted on the Mac (Source/platforms/3ds/native/LOOK_BANK_FORMAT.md).

A "look" is the authored combiner program a hand-made draw or a J2D material
states: stages with their GX argument codes, operations, texture/raster/konst
selections and swap tables, plus colour registers and konst colours. The
console never plans such a program. It reduces the program to its shape (the
canonical key below: every field that decides the native program, no colour
values), finds the shape in a bank written here, and binds the colours as
draw parameters (registers C0-C2 = vectors 0-2, konst K0-K3 = vectors 3-6,
signed registers through the vectors 8-16 of contracts.hpp).

Each shape is lowered here once by the converter's material compiler
(j3d_native_materials.compile_material, colours kept as parameters) and
checked against a GX TEV reference with swap tables, the zero raster colour
and signed registers, for random colours, texels and raster colours: exact
on fractions within one byte, and within one byte with every stage rounded.

The canonical key (C++: native/look_bank.cpp shapeKey) is, byte for byte:
  [0] stage count 1..16
  [1] signed mask: bit r-1 for register Cr (r=1..3) whose initial value is
      read and has a channel outside 0..255
  then 31 bytes per stage:
  color[4] alpha[4] colorOp[5] alphaOp[5] (operation, bias, scale, clamp, out)
  texture, coordinate          (0xff, 0xff unless the stage samples its map)
  texture swap mapping[4]      (zero unless the stage samples its map)
  raster selector              (0xff unless the stage reads the raster colour)
  raster swap mapping[4]       (zero unless the stage reads the raster colour)
  konst colour selector        (0xff unless a colour input is KONST)
  konst alpha selector         (0xff unless an alpha input is KONST)
A shape that reads an unset register, konst colour or swap table, or uses an
indirect stage, has no key (the console refuses the draw, as before)."""
from pathlib import Path
import random,struct,sys,zlib
from fractions import Fraction as F
sys.path.insert(0,str(Path(__file__).resolve().parent))
from j3d_native_materials import compile_material,Unsupported,APPROXIMATIONS
from test_native_tev_lowering import template,native_eval,wire

def clone(x):
    """A copy of plain dicts, lists and values, nothing shared (copy.deepcopy's result, much sooner)."""
    if type(x) is dict:return {k:clone(v) for k,v in x.items()}
    if type(x) is list:return [clone(v) if type(v) in (list,dict,tuple) else v for v in x]
    if type(x) is tuple:return tuple([clone(v) if type(v) in (list,dict,tuple) else v for v in x])
    return x

HALF=F(128,255)
MAGIC=b'DUSKLK01'
VERSION=1
HEADER=32
RECORD=168
MAX_BYTES=1<<20

# ---- the authored program, as the console holds it (LookSource) ----------
def new_stage():
    return dict(color=[0,0,0,0],alpha=[0,0,0,0],colorOp=[0,0,0,0,0],alphaOp=[0,0,0,0,0],coordinate=0,texture=0,raster=0,
                rasterSwap=0,textureSwap=0,konstColor=0,konstAlpha=0,textureEnabled=False,indirect=0)

def new_source():
    """LookSource{} (a cleared program: everything zero)."""
    return dict(stages=[new_stage() for _ in range(16)],colors=[[0]*4 for _ in range(4)],konst=[[0]*4 for _ in range(4)],
                swaps=[[0]*4 for _ in range(4)],colorValid=0,konstValid=0,swapValid=0,stageCount=0,texgenCount=0,channelCount=0,
                # Generator only: registers whose sign the game decides at run time (colorS10,
                # animated material registers): both signed variants are converted.
                maySigned=0,
                # Generator only: konst colours whose four bytes the game keeps summing to at
                # most 255 (J2DPictureEx's blend weights), and the lowering approximations
                # that are exact under that rule.
                konstSums=0,approved=())

def samples_texture(s):
    return s['textureEnabled'] and (any(c in (8,9) for c in s['color']) or 4 in s['alpha'])
def reads_raster(s):return any(c in (10,11) for c in s['color']) or 5 in s['alpha']
def reads_konst_color(s):return 14 in s['color']
def reads_konst_alpha(s):return 6 in s['alpha']

class NoKey(Exception):pass

def analyse(src):
    """(stage count, initially read registers {1,2,3}) or NoKey."""
    n=src['stageCount']
    if not 1<=n<=16:raise NoKey('stage count')
    written_rgb=set();written_alpha=set();initial=set()
    for i in range(n):
        s=src['stages'][i]
        if s['indirect']:raise NoKey('indirect stage')
        for code in s['color']:
            if code<8:
                r=code//2
                if code%2==0 and r not in written_rgb:initial.add(r)
                if code%2==1 and r not in written_alpha:initial.add(r)
        for code in s['alpha']:
            if code<4 and code not in written_alpha:initial.add(code)
        if samples_texture(s) and not src['swapValid']>>s['textureSwap']&1:raise NoKey('texture swap table unset')
        if reads_raster(s) and not src['swapValid']>>s['rasterSwap']&1:raise NoKey('raster swap table unset')
        for sel,used in ((s['konstColor'],reads_konst_color(s)),(s['konstAlpha'],reads_konst_alpha(s))):
            if used and 12<=sel<=31 and not src['konstValid']>>((sel-12)%4 if sel<16 else (sel-16)%4)&1:raise NoKey('konst unset')
        written_rgb.add(s['colorOp'][4]);written_alpha.add(s['alphaOp'][4])
    for r in initial:
        if r==0:raise NoKey('initial PREV read')
        if not src['colorValid']>>r&1:raise NoKey('register unset')
    return n,initial

def signed_mask(src,initial):
    return sum(1<<(r-1) for r in initial if any(not 0<=c<=255 for c in src['colors'][r]))

def key_bytes(src,signed):
    n,_=analyse(src)
    out=bytearray([n,signed])
    for i in range(n):
        s=src['stages'][i]
        out+=bytes(s['color'])+bytes(s['alpha'])+bytes(s['colorOp'])+bytes(s['alphaOp'])
        if samples_texture(s):out+=bytes([s['texture'],s['coordinate']])+bytes(src['swaps'][s['textureSwap']])
        else:out+=bytes([255,255,0,0,0,0])
        if reads_raster(s):out+=bytes([s['raster']])+bytes(src['swaps'][s['rasterSwap']])
        else:out+=bytes([255,0,0,0,0])
        out+=bytes([s['konstColor'] if reads_konst_color(s) else 255,s['konstAlpha'] if reads_konst_alpha(s) else 255])
    return bytes(out)

def fnv(data):
    h=2166136261
    for b in data:h=((h^b)*16777619)&0xffffffff
    return h

def parse_key(key):
    """A LookSource holding exactly what a key says (tests, imported misses)."""
    src=new_source();n=key[0];src['stageCount']=n;src['colorValid']=0xe;src['konstValid']=15;src['swapValid']=0
    tables=[]
    def table(mapping):
        mapping=list(mapping)
        if mapping not in tables:tables.append(mapping)
        return tables.index(mapping)
    for i in range(n):
        k=key[2+31*i:2+31*(i+1)];s=src['stages'][i]
        s['color']=list(k[0:4]);s['alpha']=list(k[4:8]);s['colorOp']=list(k[8:13]);s['alphaOp']=list(k[13:18])
        if k[18]!=255:s['textureEnabled']=True;s['texture']=k[18];s['coordinate']=k[19];s['textureSwap']=table(k[20:24])
        if k[24]!=255:s['raster']=k[24];s['rasterSwap']=table(k[25:29])
        else:s['raster']=7
        if k[29]!=255:s['konstColor']=k[29]
        if k[30]!=255:s['konstAlpha']=k[30]
    if len(tables)>4:raise NoKey('more than four swap tables')
    for t,mapping in enumerate(tables):src['swaps'][t]=mapping;src['swapValid']|=1<<t
    for r in range(1,4):src['colors'][r]=[-5,10,300,20] if key[1]>>(r-1)&1 else [10,20,30,40]
    return src

# ---- GX reference with swaps, zero raster and signed registers ------------
def konst_value(konst,selector,alpha):
    if selector<8:value=F(((8-selector)*255+4)//8,255);return value if alpha else [value]*3
    if 12<=selector<16 and not alpha:return [F(x,255) for x in konst[selector-12][:3]]
    if 16<=selector<32:value=F(konst[(selector-16)%4][(selector-16)//4],255);return value if alpha else [value]*3
    raise Unsupported('konst selector')

def wrap(v):return v if 0<=v<=1 else F(round(v*255)&255,255)

def gx_reference(src,colors,konst,samples,primary,quantize=False):
    regs=[None]+[[F(v,255) for v in colors[r][:3]] for r in range(1,4)]
    alphas=[None]+[F(colors[r][3],255) for r in range(1,4)]
    for i in range(src['stageCount']):
        s=src['stages'][i]
        t=samples.get((s['texture'],s['coordinate']),[F(0)]*4) if s['textureEnabled'] else [F(0)]*4
        swap=src['swaps'][s['textureSwap']];t=[t[c] for c in swap]
        ras=[primary[c] for c in src['swaps'][s['rasterSwap']]] if s['raster']==0 else [F(0)]*4
        def color(code):
            if code<8:return [alphas[code//2]]*3 if code%2 else regs[code//2]
            return {8:t[:3],9:[t[3]]*3,10:ras[:3],11:[ras[3]]*3,12:[F(1)]*3,13:[HALF]*3,14:konst_value(konst,s['konstColor'],False),15:[F(0)]*3}[code]
        def scalar(code):
            if code<4:return alphas[code]
            return {4:t[3],5:ras[3],6:konst_value(konst,s['konstAlpha'],True),7:F(0)}[code]
        def lane(a,b,c,d,operation,is_alpha):
            op,bias,scale,clamp,_=operation;out=[]
            a,b,c=[[wrap(v) for v in x] for x in (a,b,c)]
            for n in range(1 if is_alpha else 3):
                if op>=8:
                    kind,equal=(op>>1)&3,op&1
                    x,y=(a[0],b[0]) if kind==0 and not is_alpha else (a[n],b[n])
                    hit=(x==y) if equal else (x>y)
                    v=d[n]+(c[n] if hit else 0)
                else:
                    lerp=a[n]*(1-c[n])+b[n]*c[n];v=d[n]+(lerp if op==0 else -lerp)+[0,HALF,-HALF,0][bias]
                    v=v/2 if scale==3 else v*(1<<scale)
                v=min(F(1),max(F(0),v)) if clamp else v
                out.append(F(round(v*255),255) if quantize else v)
            return out
        rgb=lane(*[color(x) for x in s['color']],s['colorOp'],False)
        alpha=lane(*[[scalar(x)] for x in s['alpha']],s['alphaOp'],True)
        regs[s['colorOp'][4]],alphas[s['alphaOp'][4]]=rgb,alpha[0]
    return [min(F(1),max(F(0),v)) for v in regs[0]+[alphas[0]]]

# ---- lowering ---------------------------------------------------------------
RASTER={0:4,1:5}
def material(src,colors,konst):
    m=clone(template());stages=[]
    for i in range(src['stageCount']):
        s=src['stages'][i];rgb=list(s['color']);alpha=list(s['alpha'])
        if s['raster']==7:
            # GX_COLOR_ZERO: the raster colour reads zero.
            rgb=[15 if c in (10,11) else c for c in rgb];alpha=[7 if c==5 else c for c in alpha]
        sampled=s['textureEnabled']
        stages.append({'rgb':tuple(rgb),'rgb_op':tuple(s['colorOp']),'alpha':tuple(alpha),'alpha_op':tuple(s['alphaOp']),
                       'coordinate':s['coordinate'] if sampled else 255,'texture_slot':s['texture'] if sampled else 255,
                       'raster':RASTER.get(s['raster'],255),'raster_swap':tuple(src['swaps'][s['rasterSwap']]),
                       'texture_swap':tuple(src['swaps'][s['textureSwap']]),
                       'konst_color_selector':s['konstColor'],'konst_alpha_selector':s['konstAlpha']})
    m['stages']=stages;m['textures']=list(range(8));m['generators']=[(1,4,60,255)]*8
    m['registers']=[tuple(colors[r]) for r in range(1,4)]+[(0,0,0,255)]
    m['konst']=[tuple(k) for k in konst]
    m['states']=dict(m['states'],blend=(1,4,5,3),alpha=(7,0,1,7,0,255,255,255),depth=(0,3,0,255),cull=0,early_depth=0)
    return m

def random_values(rng,signed,konst_sums=0):
    colors=[[0,0,0,255]]
    for r in range(1,4):
        if signed>>(r-1)&1:
            v=[rng.randrange(-1024,1024) for _ in range(4)]
            if all(0<=c<=255 for c in v):v[rng.randrange(4)]=rng.choice([-1,-200,256,900])
        else:v=[rng.choice([rng.randrange(256),0,255,128,127]) for _ in range(4)]
        colors.append(v)
    konst=[]
    for k in range(4):
        if konst_sums>>k&1:
            # Weights w*255/sum, each rounded down (J2DPictureEx::setTevKColor).
            w=[rng.choice([0,1,rng.random()]) for _ in range(4)];total=sum(w) or 1
            konst.append([int(x*255/total) for x in w])
        else:konst.append([rng.choice([rng.randrange(256),0,255]) for _ in range(4)])
    return colors,konst

class Entry:
    __slots__=('key','record','units','stages_in','worst')

def lower(src,signed,rng,trials):
    """Entry for one shape and signed variant, or Unsupported."""
    key=key_bytes(src,signed)
    sums=src.get('konstSums',0)
    colors,konst=random_values(rng,signed,sums)
    APPROXIMATIONS.clear()
    record,receipt=compile_material(material(src,colors,konst),allow_normalized_arithmetic=True,preserve_color_parameters=True,allow_native_temporaries=True)
    refused=[a for a in receipt['approximations'] if a not in src.get('approved',())]
    if refused:raise Unsupported('approximation: '+', '.join(refused))
    units=[(b['image'],b['coordinate']) for b in receipt['bindings']]
    if any(b['projective'] for b in receipt['bindings']):raise Unsupported('projective unit')
    if not 1<=len(record['stages'])<=6:raise Unsupported('native stage count')
    worst=[F(0),F(0)]
    # GX rounds every stage to bytes; a later x2 or x4 scale multiplies that
    # rounding, which one merged native stage does not repeat.
    scale=max([1]+[[1,2,4,1][src['stages'][i][op][2]] for i in range(src['stageCount']) for op in ('colorOp','alphaOp')])
    for _ in range(trials):
        colors,konst=random_values(rng,signed,sums)
        m=material(src,colors,konst)
        pick=lambda:F(rng.choice([rng.randrange(256),0,255,128,127]),255)
        samples={(t,c):[pick() for _ in range(4)] for t in range(8) for c in range(8)}
        primary=[pick() for _ in range(4)]
        for quantize in (0,1):
            expected=gx_reference(src,colors,konst,samples,primary,bool(quantize))
            got=native_eval(wire(record,m),receipt['bindings'],samples,primary,bool(quantize))
            worst[quantize]=max(worst[quantize],max(abs(x-y) for x,y in zip(expected,got))*255)
    if worst[0]>1 or worst[1]>max(1,scale/2):raise Unsupported(f'reference mismatch {float(worst[0]):.3f}/{float(worst[1]):.3f} bytes')
    e=Entry();e.key=key;e.record=record;e.units=units;e.stages_in=src['stageCount'];e.worst=worst
    return e

def variants(src):
    """Signed masks the console may meet for this program."""
    _,initial=analyse(src)
    may=sum(1<<(r-1) for r in initial if src['maySigned']>>r&1 or any(not 0<=c<=255 for c in src['colors'][r]))
    fixed=signed_mask(src,initial)
    out=[];m=may
    while True:
        out.append(m|fixed)
        if m==0:break
        m=(m-1)&may
    return sorted(set(out))

# ---- bank bytes (LOOK_BANK_FORMAT.md) ----------------------------------------
SOURCES=['primary','texture0','texture1','texture2','constant','previous','buffer']
FUNCTIONS=['replace','modulate','add','addSigned','interpolate','subtract','dot3','multiplyAdd','addMultiply']
COLOR_OPERANDS=['color','oneMinusColor','alpha','oneMinusAlpha','red','oneMinusRed','green','oneMinusGreen','blue','oneMinusBlue']
ALPHA_OPERANDS=['alpha','oneMinusAlpha','red','oneMinusRed','green','oneMinusGreen','blue','oneMinusBlue']

def stage_bytes(s):
    if s is None:
        s={'rgb':['previous','primary','primary'],'alpha':['previous','primary','primary'],'rgb_operand':['color']*3,'alpha_operand':['alpha']*3,
           'rgb_function':'replace','alpha_function':'replace','rgb_scale':0,'alpha_scale':0,'constant':0xffffffff}
    b=bytes(SOURCES.index(x) for x in s['rgb'])+bytes(SOURCES.index(x) for x in s['alpha'])
    b+=bytes(COLOR_OPERANDS.index(x) for x in s['rgb_operand'])+bytes(ALPHA_OPERANDS.index(x) for x in s['alpha_operand'])
    b+=bytes([FUNCTIONS.index(s['rgb_function']),FUNCTIONS.index(s['alpha_function']),s['rgb_scale'],s['alpha_scale']])
    b+=struct.pack('<I',s['constant'])+bytes(s.get('constant_bindings',[0,0,0,0]))
    assert len(b)==24
    return b

def encode(entries):
    entries=sorted(entries,key=lambda e:(fnv(e.key),e.key))
    keys=[e.key for e in entries]
    if len(set(keys))!=len(keys):raise ValueError('duplicate look key')
    if not 1<=len(entries)<=65535:raise ValueError('look count')
    blob=b''.join(keys)
    records=bytearray();offset=0
    for e in entries:
        stages=e.record['stages'];units=e.units
        maps=[u[0] for u in units]+[0]*(3-len(units));coords=[u[1] for u in units]+[0]*(3-len(units))
        records+=struct.pack('<IIHBBBB',fnv(e.key),offset,len(e.key),len(stages),(1<<len(units))-1,
                             e.record.get('buffer_rgb_mask',0),e.record.get('buffer_alpha_mask',0))
        records+=bytes(maps)+bytes(coords)+struct.pack('<I',e.record.get('buffer_color',0))
        for n in range(6):records+=stage_bytes(stages[n] if n<len(stages) else None)
        offset+=len(e.key)
    assert len(records)==RECORD*len(entries)
    body=bytes(records)+blob
    total=HEADER+len(body)
    if total>MAX_BYTES:raise ValueError('look bank too large')
    head=MAGIC+struct.pack('<IIIII',VERSION,total,len(entries),HEADER+len(records),len(blob))
    crc=zlib.crc32(head+body)&0xffffffff
    return head+struct.pack('<I',crc)+body

def decode(data):
    """Independent reader (tests): [(key, record fields)]."""
    if data[:8]!=MAGIC:raise ValueError('magic')
    version,total,count,blob_at,blob_bytes,crc=struct.unpack_from('<IIIIII',data,8)
    if version!=VERSION or total!=len(data) or blob_at!=HEADER+RECORD*count or blob_at+blob_bytes!=total:raise ValueError('layout')
    if zlib.crc32(data[:28]+data[32:])&0xffffffff!=crc:raise ValueError('crc')
    out=[]
    for n in range(count):
        at=HEADER+RECORD*n
        h,offset,length,stages,mask,brgb,balpha=struct.unpack_from('<IIHBBBB',data,at)
        key=data[blob_at+offset:blob_at+offset+length]
        if fnv(key)!=h:raise ValueError('hash')
        out.append((key,dict(stages=stages,mask=mask,maps=tuple(data[at+14:at+17]),coords=tuple(data[at+17:at+20]),
                             stage_bytes=data[at+24:at+RECORD])))
    return out

def cpp_bytes(data,name):
    lines=[]
    for at in range(0,len(data),24):
        lines.append('    '+','.join(f'0x{b:02x}' for b in data[at:at+24])+',')
    return '\n'.join(lines)

def build(sources,trials,rng=None,report=None):
    """Bank entries for every (named) program and its signed variants.
    sources: iterable of (name, LookSource). Returns (entries, rows)."""
    rng=rng or random.Random(2027)
    entries={};rows=[]
    for name,src in sources:
        try:
            masks=variants(src)
        except NoKey as error:
            rows.append(dict(name=name,status='no_key',reason=str(error)));continue
        for signed in masks:
            key=key_bytes(src,signed)
            if key in entries:
                rows.append(dict(name=name,status='shared',signed=signed));continue
            try:
                e=lower(src,signed,rng,trials)
            except Unsupported as error:
                rows.append(dict(name=name,status='unsupported',signed=signed,reason=str(error),key=key.hex()));continue
            entries[key]=e
            rows.append(dict(name=name,status='converted',signed=signed,native_stages=len(e.record['stages']),units=len(e.units),
                             worst_exact=float(e.worst[0]),worst_rounded=float(e.worst[1])))
    return list(entries.values()),rows
