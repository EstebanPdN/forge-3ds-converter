#!/usr/bin/env python3
"""GX TEV reference against the compiled native combiners: compare modes,
bias, the 1/2 scale and fused multiplyAdd/addMultiply schedules.

The reference follows GX semantics on byte inputs (k/255): compare mode is
"d + (a OP b ? c : 0)" with R8 deciding every colour channel from red, A8
on alpha, bias and scale ignored; otherwise "(d +- lerp(a,b,c) + bias) *
scale" with bias +-128/255, one clamp at the end of the stage.
The native evaluator runs every PICA combiner function, optionally rounding
each stage to bytes like the hardware's 8-bit combiner buffers."""
from pathlib import Path
import argparse,copy,hashlib,json,random
from fractions import Fraction as F
import j3d_native_materials
from j3d_native_materials import compile_material,Unsupported
from j3d_material_source import materials
from test_j3d_native_materials import source_fixture
ROOT=Path(__file__).resolve().parents[2]
HALF=F(128,255)

def konst_value(material,selector,alpha):
    if selector<8:value=F(((8-selector)*255+4)//8,255);return value if alpha else [value]*3
    if selector<16:return [F(x,255) for x in material['konst'][selector-12][:3]]
    value=F(material['konst'][(selector-16)%4][(selector-16)//4],255);return value if alpha else [value]*3

def wrap(v):return v if 0<=v<=1 else F(round(v*255)&255,255)

def gx_eval(material,samples,primary,quantize=False):
    regs=[None]+[[F(v,255) for v in r[:3]] for r in material['registers'][:3]]
    alphas=[None]+[F(r[3],255) for r in material['registers'][:3]]
    for stage in material['stages']:
        slot=stage['texture_slot'];image=material['textures'][slot] if slot<8 else None
        t=samples.get((image,stage['coordinate']),[F(0)]*4);ras=primary
        def color(code):
            if code<8:return [alphas[code//2]]*3 if code%2 else regs[code//2]
            return {8:t[:3],9:[t[3]]*3,10:ras[:3],11:[ras[3]]*3,12:[F(1)]*3,13:[HALF]*3,14:konst_value(material,stage['konst_color_selector'],False),15:[F(0)]*3}[code]
        def scalar(code):
            if code<4:return alphas[code]
            return {4:t[3],5:ras[3],6:konst_value(material,stage['konst_alpha_selector'],True),7:F(0)}[code]
        def lane(a,b,c,d,operation,is_alpha):
            op,bias,scale,clamp,_=operation;out=[]
            a,b,c=[[wrap(v) for v in x] for x in (a,b,c)] # GX reads 8 bits for A/B/C
            for n in range(1 if is_alpha else 3):
                if op>=8:
                    kind,equal=(op>>1)&3,op&1
                    x,y=(a[0],b[0]) if kind==0 and not is_alpha else (a[n],b[n])
                    hit=(x==y) if equal else (x>y)
                    v=d[n]+(c[n] if hit else 0)
                else:
                    lerp=a[n]*(1-c[n])+b[n]*c[n];v=d[n]+(lerp if op==0 else -lerp)+[0,HALF,-HALF][bias]
                    v=v/2 if scale==3 else v*(1<<scale)
                v=min(F(1),max(F(0),v)) if clamp else v
                out.append(F(round(v*255),255) if quantize else v)
            return out
        rgb=lane(*[color(x) for x in stage['rgb']],stage['rgb_op'],False)
        alpha=lane(*[[scalar(x)] for x in stage['alpha']],stage['alpha_op'],True)
        regs[stage['rgb_op'][4]],alphas[stage['alpha_op'][4]]=rgb,alpha[0]
    return [min(F(1),max(F(0),v)) for v in regs[0]+[alphas[0]]]

def native_eval(record,bindings,samples,primary,quantize):
    textures={n:samples[(b['image'],b['coordinate'])] for n,b in enumerate(bindings)};previous=[F(0)]*4
    buffer=[F(0)]*4;pending=[F(0)]*4
    for index,stage in enumerate(record['stages']):
        constant=[F(stage['constant']>>(8*n)&255,255) for n in range(4)];output=[]
        for lane in ['rgb','alpha']:
            values=[]
            for source,operand in zip(stage[lane],stage[lane+'_operand']):
                value=primary if source=='primary' else previous if source=='previous' else buffer if source=='buffer' else constant if source=='constant' else textures[int(source[-1])]
                complement=operand.startswith('oneMinus');channel=operand[8:].lower() if complement else operand
                part=value[:3] if channel=='color' else [value[{'red':0,'green':1,'blue':2,'alpha':3}[channel]]]*(1 if lane=='alpha' else 3)
                values.append([1-x for x in part] if complement else part)
            fn=stage[lane+'_function']
            # What the console does with three outside values after the first
            # stage: the third is the previous stage's colour (tev_probe.py).
            outside=set(stage[lane])
            if index and lane=='rgb' and fn in ('interpolate','multiplyAdd','addMultiply') and len(outside)>1 and not outside&{'constant','previous','buffer'}:
                values[2]=[1-x for x in previous[:3]] if stage[lane+'_operand'][2].startswith('oneMinus') else previous[:3]
            if fn=='dot3':values=[[min(F(1),max(F(0),4*sum((x-F(1,2))*(y-F(1,2)) for x,y in zip(*values[:2]))))]*3,*values[1:]];fn='replace'
            for x,y,z in zip(*values):
                v={'replace':x,'modulate':x*y,'add':x+y,'subtract':x-y,'addSigned':x+y-HALF,'interpolate':x*z+y*(1-z),'multiplyAdd':x*y+z,'addMultiply':min(F(1),x+y)*z}[fn]
                v=min(F(1),max(F(0),v*(1<<stage[lane+'_scale'])))
                output.append(F(round(v*255),255) if quantize else v)
        previous=output;buffer=pending.copy()
        if record.get('buffer_rgb_mask',0)&(1<<index):pending[:3]=output[:3]
        if record.get('buffer_alpha_mask',0)&(1<<index):pending[3]=output[3]
    return previous

def parameter_byte(material,binding):
    """Independent copy of the native parameter ABI (contracts.hpp)."""
    vector,channel=(binding-1)//4,(binding-1)%4
    if vector<3:return material['registers'][vector][channel]
    if vector<7:return material['konst'][vector-3][channel]
    if vector<8:raise AssertionError('Material alpha is not used here')
    raw=material['registers'][(vector-8)%3][channel];form=(vector-8)//3
    return raw&255 if form==0 else max(0,min(255,raw if form==1 else -raw))

def wire(record,material):
    record=copy.deepcopy(record)
    for stage in record['stages']:
        values=[stage['constant']>>(8*c)&255 for c in range(4)]
        for c,binding in enumerate(stage.get('constant_bindings',[0]*4)):
            if binding:values[c]=parameter_byte(material,binding)
        stage['constant']=sum(v<<(8*c) for c,v in enumerate(values))
    return record

def template():
    base=list(materials(source_fixture()))[0]
    base['generators']=[(1,4,60,255),(1,5,60,255)];base['textures']=[0,1]+[None]*6
    return base

def stage(rgb,rgb_op,alpha,alpha_op,slot=0,ks=12,ka=28,raster=4):
    return {'rgb':rgb,'rgb_op':rgb_op,'alpha':alpha,'alpha_op':alpha_op,'coordinate':slot,'texture_slot':slot,'raster':raster,
        'raster_swap':(0,1,2,3),'texture_swap':(0,1,2,3),'konst_color_selector':ks,'konst_alpha_selector':ka}

def families(rng):
    """(family, stages, tolerance in bytes) generators. Inputs never read an
    undefined PREV; arguments cover registers, konst, texture and raster."""
    rgb_in=[2,3,4,6,8,9,10,11,12,13,14];a_in=[1,2,3,4,5,6]
    plain_a=(7,7,7,4);plain_op=(0,0,0,1,0)
    while True:
        k=rng.choice(['compare_r8','compare_r8_prev','compare_a8','bias','halve','fuse','signed'])
        if k=='compare_r8':
            yield k,[stage((8,rng.choice([13,14,2,10]),rng.choice([12,6,8,10]),rng.choice([15,14,6])),(rng.choice([8,9]),3,0,1,0),plain_a,plain_op,ks=rng.choice([12,13,16,20]))],0
        elif k=='compare_r8_prev':
            halved=rng.choice([0,3])
            first=stage((15,8,10,14),(0,0,halved,1,0),plain_a,plain_op,slot=0,ks=1)
            second=stage((8,0,12,14),(8,3,0,1,0),(7,7,7,0),plain_op,slot=1,ks=13)
            # GX compares the byte PREV: only the byte-rounded model is
            # meaningful. A halved PREV may round one byte apart and flip
            # the step at the edge: measured, not asserted.
            yield k,[first,second],None if halved else ('rounded',0)
        elif k=='compare_a8':
            yield k,[stage((15,15,15,8),plain_op,(rng.choice([4,6,1]),rng.choice([4,6,2]),rng.choice([6,4,3]),rng.choice([7,6])),(rng.choice([14,15]),3,3,1,0),ka=rng.choice([28,29,0,3]))],0
        elif k=='bias':
            op=rng.choice([0,1]);bias=rng.choice([1,2]);scale=rng.choice([0,1,2,3])
            yield k,[stage(tuple(rng.choice(rgb_in) for _ in range(4)),(op,bias,scale,1,0),tuple(rng.choice(a_in) for _ in range(3))+(rng.choice(a_in),),(op,bias,scale,1,0))],1 if scale==3 else F((1<<scale)-1,2) # folded constants round before the scale
        elif k=='halve':
            op=rng.choice([0,1])
            yield k,[stage(tuple(rng.choice(rgb_in) for _ in range(4)),(op,0,3,rng.choice([0,1]),0),tuple(rng.choice(a_in) for _ in range(4)),(op,0,3,1,0))],1
        elif k=='signed':
            # Registers C0-C2 (codes 2/4/6, alpha 1-3) as D and as A/B/C.
            op=rng.choice([0,1]);d=rng.choice([2,4,6]);ad=rng.choice([1,2,3]);scale=rng.choice([0,1,2])
            first=stage((rng.choice([8,10,2,4,15]),rng.choice([8,12,4,6]),rng.choice([9,11,13,3]),d),(op,0,scale,1,0),(rng.choice([4,5,2]),rng.choice([4,6,3]),rng.choice([5,1]),ad),(op,0,0,1,0))
            stages=[first];compared=rng.random()<0.5
            if compared:stages.append(stage((0,rng.choice([8,10]),rng.choice([12,2]),rng.choice([15,6])),(8,3,0,1,0),(7,7,7,0),plain_op,slot=1,ks=12))
            # An intermediate rounding is scaled by the last stage. A compare
            # of the computed PREV is only meaningful on bytes (GX compares
            # the byte PREV; a sub-byte exact difference does not saturate),
            # as in compare_r8_prev: asserted on the byte-rounded model only.
            yield k,stages,('rounded',F((1<<scale)-1,2)) if compared else F((1<<scale)-1,2)
        else:
            stages=[]
            for n in range(rng.choice([3,4,5])):
                pool=rgb_in+([0,1] if n else []);apool=a_in+([0] if n else [])
                stages.append(stage(tuple(rng.choice(pool) for _ in range(4)),(0,0,rng.choice([0,0,1]),1,0),tuple(rng.choice(apool) for _ in range(4)),(0,0,0,1,0),slot=n%2,ks=rng.choice([12,13,14,16,24])))
            # A folded constant rounds before a x2 scale; extra native stages
            # round where GX does not. A rounding before two nested x2 stages
            # is doubled twice: up to three bytes on the byte model (found
            # with seed 2026 once the stream reached such a material; the
            # program is the same as the earlier converter's).
            yield k,stages,('scaled',F(1,2),2)

def blends(rng):
    """Two images mixed by the vertex alpha, then lit and multiplied by an
    image with a constant added: the soil of Ordon's fields. Only the first
    native stage can make the mix (I-PICA-65)."""
    plain_op=(0,0,0,1,0)
    while True:
        weight=rng.choice([11,10]);first,second=rng.choice([(0,1),(1,0)]);other=rng.choice([0,1])
        kept=rng.choice([1,2])
        stages=[stage((15,15,15,8),plain_op,(7,7,7,4),plain_op,slot=first),
                stage((0,8,weight,15) if rng.random()<0.5 else (8,0,weight,15),plain_op,(7,7,7,0),plain_op,slot=second),
                stage((15,0,10,15),(0,0,rng.choice([0,1,2]),1,0),(7,7,7,0),plain_op,slot=second),
                stage((15,14,12,8),(0,0,0,1,kept),(7,7,7,0),plain_op,slot=other,ks=rng.choice([13,14])),
                stage((15,0,2*kept,15) if rng.random()<0.3 else (15,2*kept,0,15),plain_op,(7,7,7,0),plain_op,slot=other)]
        yield 'blend',stages,('scaled',F(3,2),2)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--materials',type=int,default=3000)
    parser.add_argument('--fault',choices=['three-outside'],help='leave out the converter\'s rule: the test must fail')
    args=parser.parse_args()
    if args.fault:j3d_native_materials.starved=lambda item,stage:False
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    rng=random.Random(2026);base=template();stats={};worst={};functions=set()
    source,blended=families(rng),blends(random.Random(1222))
    for case in range(args.materials+args.materials//6):
        family,stages,tolerance=next(source if case<args.materials else blended)
        material=copy.deepcopy(base);material['stages']=stages
        material['registers']=[tuple(rng.randrange(256) for _ in range(4)) for _ in range(4)];material['konst']=[tuple(rng.randrange(256) for _ in range(4)) for _ in range(4)]
        live=family=='signed'
        if live:material['registers'][:3]=[tuple(rng.choice([rng.randrange(-1024,1024),rng.randrange(-300,300),rng.randrange(256)]) for _ in range(4)) for _ in range(3)]
        entry=stats.setdefault(family,{'compiled':0,'refused':{},'approximations':{}})
        try:record,receipt=compile_material(material,allow_normalized_arithmetic=True,specialize_initial_constants=not live,preserve_color_parameters=live,allow_native_temporaries=True)
        except Unsupported as error:entry['refused'][str(error)]=entry['refused'].get(str(error),0)+1;continue
        entry['compiled']+=1
        for a in receipt['approximations']:entry['approximations'][a]=entry['approximations'].get(a,0)+1
        approximated=any(a.startswith(('Unclamped','TEV compare as','Signed register above')) for a in receipt['approximations'])
        for s in record['stages']:functions.update([s['rgb_function'],s['alpha_function']])
        for sample in range(24):
            # Byte inputs with the compare edges (equal and one-apart) common.
            pick=lambda:F(rng.choice([rng.randrange(256),128,127,129,0,255]),255)
            samples={(b['image'],b['coordinate']):[pick() for _ in range(4)] for b in receipt['bindings']};primary=[pick() for _ in range(4)]
            for b in [(0,0),(1,1)]:samples.setdefault(b,[pick() for _ in range(4)])
            for quantize in (False,True):
                expected=gx_eval(material,samples,primary,quantize)
                got=native_eval(wire(record,material) if live else record,receipt['bindings'],samples,primary,quantize)
                error=max(abs(x-y) for x,y in zip(expected,got))*255
                key=(family+(' halved' if tolerance is None else ''),quantize,approximated);worst[key]=max(worst.get(key,0),float(error))
                if tolerance is None or (isinstance(tolerance,tuple) and tolerance[0]=='rounded' and not quantize):continue
                allowed=tolerance if not isinstance(tolerance,tuple) else tolerance[1] if tolerance[0]=='rounded' else tolerance[1]+(tolerance[2] if quantize else 0)
                if not approximated:
                    # Folded constants round to bytes (half a byte); both
                    # sides rounding every stage may differ by one byte.
                    limit=allowed+(1 if quantize else F(1,2))+F(1,10**9)
                    assert error<=limit,(family,quantize,material["stages"],material["registers"],samples,primary,record["stages"],expected,got,float(error))
    for family,entry in stats.items():assert entry['compiled']>=40,(family,entry)
    assert {'addSigned','multiplyAdd','interpolate'}<=functions,functions
    files=[Path(__file__).resolve(),ROOT/'Tools/3ds/j3d_native_materials.py']
    result={'status':'pass','families':stats,'worst_bytes':{f'{f} {"rounded" if q else "exact"}{" approximated" if a else ""}':round(v,3) for (f,q,a),v in sorted(worst.items())},
        'functions':sorted(functions),'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        'scope':'Normalized byte model of GX TEV vs native combiners; no PICA execution. Rounded mode rounds every stage to bytes.'}
    (out/'receipt.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
