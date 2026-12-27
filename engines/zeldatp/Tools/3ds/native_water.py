"""Offline water conversion: the verified room models (ROOMS) and every model
whose material repeats one of their templates (native_indirect.derive)."""
from forge_core import sum_of
from math import cos, floor, sin, tau
from struct import unpack_from
from native_mesh_pack import MOTION_PHASES

# (material index, shape, motion texture, width, signed rotation, texture matrix)
ROOMS = {
    'd579c0a063bcf0c0fcc21d10890ad1c5ef84e70bf0b42839dd9bddc443b280a3': (0,0,1,32,32766,1),
    '8c0f6004312cf795a575648b273ac89a18fb5bf94e3752588bc8a24a9909991c': (0,0,1,32,-10924,1),
    '9e373d9a7005094d0fc347652d05a0c3d9478d2eda74d8b599dc81347bdd5d7a': (20,11,9,128,32766,2),
    '78d91739eac60469a0ce696c7719b306b9ab9d72da3489eda1ca17a1c4f4395b': (27,34,7,256,-10924,2),
}


def recipe(data):
    return ROOMS.get(sum_of(data))


def recipes(data):
    base=recipe(data)
    if not base:
        from native_indirect import derive,deriving
        return () if deriving() else derive(data)
    if base[3]==256:
        return base,(28,31,7,256,-10924,2)
    return (base,)


def motion_code(data,spec):
    """Producer motion code (J3DModel.cpp nativeGameParameters) of a recipe."""
    if spec[3]==32:return 4 if spec[4]==32766 else 5
    if recipe(data) and spec[0]==28 and spec[3]==256:return 3  # crest
    if spec[3]==128:return 1
    return 2 if spec[4]==-10924 else 7


def scene_copy_image(data):
    """TEX1 index the renderer's scene snapshot replaces, or None."""
    from native_indirect import scene_copy_image as find
    base=recipe(data)
    if base:return 0 if base[3]==32 else None
    return find(data,recipes(data))


def samples(data,block,meshes,bindings):
    from native_indirect import deriving
    if deriving():return {}
    tracks={}
    for spec in recipes(data):
        tracks.update(track_for(spec,block,meshes,bindings,warp_scale(data,spec),motion_code(data,spec)==3))
    return tracks


def warp_scale(data,spec):
    """Scale of the warp's texture matrix: 8 or 7 for a scene read (the
    producer checks the live value against the bank's flag), 1 for shine."""
    if spec[3]!=32:return 1
    from j3d_native_geometry import sections
    from native_indirect import texture_srt
    srt=texture_srt(sections(data)['MAT3'],spec[0],spec[5])
    if not srt or srt['scale'][0]!=srt['scale'][1] or srt['scale'][0] not in (7.,8.):
        raise ValueError('Scene warp scale')
    return int(srt['scale'][0])


def track_for(spec, block, meshes, bindings, scale=None, crest=False):
    _,shape,image,width,angle,_=spec
    header=unpack_from('>I',block,12)[0]+32*image
    base=header+unpack_from('>i',block,header+28)[0]
    screen=width==32
    if screen:
        # Width 32 names the scene read (renderer motion width 32); its
        # field may be any square repeating I4 or IA4 image (F_SP104: IA4
        # 128x128 at scale 7).
        width=unpack_from('>H',block,header+2)[0]
        kinds=(0,2)
        scale=8 if scale is None else scale
    else:
        kinds=(0,)
        scale=1
    if (block[header] not in kinds or block[header+6:header+8]!=bytes((1,1)) or
            unpack_from('>HH',block,header+2)!=(width,width) or width<8 or width&(width-1)):
        raise ValueError('Expected a square repeating I4 displacement field')
    # The first image has bias -1 and a single bilinear lookup at level zero.
    field=bytearray(width*width)
    if block[header]==2:
        # IA4: 8x4 tiles of one byte a texel. GX feeds the indirect unit
        # (alpha, blue, green) = (A, I, I); the matrix (native_indirect
        # template) offsets s by A + I and t by I. The track carries one
        # level for both: (A + I) / 2 keeps s exact; t moves by (A - I) / 2
        # (A and I correlate 0.98 in F_SP104, A = I - 1 on most texels).
        for i,byte in enumerate(block[base:base+width*width]):
            tile,cell=divmod(i,32)
            row,col=divmod(tile,width//8)
            x=8*col+cell%8
            y=4*row+cell//8
            field[width*y+x]=round(((byte>>4)+(byte&15))*17/2)
    else:
        for i,byte in enumerate(block[base:base+width*width//2]):
            tile,cell=divmod(i,32)
            row,col=divmod(tile,width//8)
            x=8*col+2*(cell%4)
            y=8*row+cell//4
            field[width*y+x]=(byte>>4)*17
            field[width*y+x+1]=(byte&15)*17
    def texel(x,y):
        return field[(y%width)*width+x%width]
    def bilinear(x,y):
        ix,iy=floor(x),floor(y)
        a,b=x-ix,y-iy
        lo=(1-a)*texel(ix,iy)+a*texel(ix+1,iy)
        hi=(1-a)*texel(ix,iy+1)+a*texel(ix+1,iy+1)
        return round(lo*(1-b)+hi*b)
    rotation=((angle & 65535)>>3)*tau/8192
    c,s=cos(rotation),sin(rotation)
    tracks={}
    for mesh,entry in zip(meshes,bindings,strict=True):
        if entry['source_shape']!=shape:
            continue
        vertices=mesh['vertices']=list(mesh['vertices'])
        stride=(len(vertices)*4+15)&~15
        frames=128 if screen else MOTION_PHASES
        result=bytearray(stride*frames)
        for n,v in enumerate(vertices):
            if v['weights']!=[255,0,0,0]:raise ValueError('Motion requires rigid geometry')
            if not screen and not crest:
                # The compare threshold uses half the incoming red channel
                # (linear in it: any authored red, rounded to 1/510). The wave
                # crest of F_SP103 compares nothing. It is told by its model
                # (motion_code): the shine of the City in the Sky's fountain
                # is material 28 too.
                v['color'][0]=(v['color'][0]+1)//2
            u,w=v['uv'][0]
            x=(((u-.5)*c-(w-.5)*s)*scale+.5)*width-.5
            y=(((w-.5)*c+(u-.5)*s)*scale+.5)*width-.5
            table=[bilinear(x+i*width/frames,y+i*width/frames) for i in range(frames)]
            for f,level in enumerate(table):
                pos=f*stride+n*4
                result[pos:pos+4]=bytes((255,level,table[(f+1)%frames],128))
        tracks[mesh['id']]=(32 if screen else width,bytes(result))
    if len(tracks)!=1:
        raise ValueError('Expected a single motion mesh')
    return tracks


CHANNELS=('red','green','blue','alpha')


def screen_equation(source):
    """(texture operand, raster alpha operand, alpha scale) of a verified
    one-stage scene read (native_indirect.SCREEN_TEMPLATES): color = TEXC
    (lerp(0, 1, TEXC) or 0 + TEXC), alpha = K3A * RASA times 1, 2 or 4,
    no bias, add. Swaps read one channel or keep RGBA order."""
    if len(source['stages'])!=1:raise ValueError('Scene read needs one stage')
    st=source['stages'][0]
    if st['texture_slot']!=0 or st['coordinate']!=0 or st['raster']!=4:raise ValueError('Scene read order')
    if st['rgb'] not in ((15,12,8,15),(15,15,15,8)) or st['rgb_op'][:3]!=(0,0,0) or st['rgb_op'][4]!=0:
        raise ValueError('Scene read color equation')
    if st['alpha']!=(7,6,5,7) or st['alpha_op'][:2]!=(0,0) or st['alpha_op'][2]>2 or st['alpha_op'][4]!=0 or st['konst_alpha_selector']!=31:
        raise ValueError('Scene read alpha equation')
    swap=st['texture_swap']
    if swap[:3]==(0,1,2):color='color'
    elif swap[0]==swap[1]==swap[2]:color=CHANNELS[swap[0]]
    else:raise ValueError('Scene read texture swap')
    return color,CHANNELS[st['raster_swap'][3]],st['alpha_op'][2]


def stage_program(source):
    # Multiplicative water shine. The normalized threshold is
    # 7/16 + maskA * vertexRed/2. Four successive operations turn
    # max(maskB-threshold,0) into a near-binary mask with gain 256.
    def stage(fn, args, operands, scale=0):
        return dict(rgb=args,rgb_function=fn,rgb_operand=operands,rgb_scale=scale,
                    alpha=['previous','primary','primary'],alpha_function='replace',
                    alpha_operand=['alpha']*3,alpha_scale=0,constant=0xffffffff)
    first=stage('multiplyAdd',['texture0','primary','constant'],['red','red','color'])
    first.update(alpha=['constant','primary','primary'],alpha_function='modulate',
                 constant=0xff707070,constant_bindings=[0,0,0,28])
    diff=stage('subtract',['texture1','previous','primary'],['red','red','color'],2)
    gains=[stage('add',['previous','previous','primary'],['color']*3,2) for _ in range(2)]
    finish=stage('add',['previous','constant','primary'],['color']*3)
    finish['constant_bindings']=[17,18,19,0]
    bindings=[dict(image=source['textures'][i],coordinate=i,projective=False,
                   source_generator=source['generators'][i]) for i in (0,1)]
    if source['motion_code'] in (4,5):
        # A projected read of the most recent scene snapshot. Alpha comes
        # from the original animated parameter and the interpolated mesh.
        color,alpha_operand,alpha_scale=screen_equation(source)
        out=stage('replace',['texture0','primary','primary'],[color]*3)
        out.update(alpha=['constant','primary','primary'],alpha_function='modulate',
                   alpha_operand=['alpha',alpha_operand,'alpha'],alpha_scale=alpha_scale,
                   constant_bindings=[0,0,0,28])
        return [out],[dict(image=source['textures'][0],coordinate=0,projective=True,source_generator=source['generators'][0])]
    if source['motion_code']==3:
        # Additive crest uses the original vertex alpha, the two textures
        # and current colors. Its final alpha is 223 + their product and wraps
        # past 255: native_alpha_windows.py makes a draw of each side.
        a=stage('modulate',['primary','constant','primary'],['alpha','color','color'])
        a.update(alpha=['primary','texture0','primary'],alpha_function='modulate',
                 constant_bindings=[5,6,7,0])
        b=stage('add',['previous','constant','primary'],['color']*3)
        b.update(alpha=['previous','texture1','constant'],alpha_function='multiplyAdd',
                 constant=0xdfffffff,constant_bindings=[1,2,3,0])
        return [a,b],bindings
    return [first,diff,*gains,finish],bindings

def wave_windows(material, record, bindings):
    """Compile the wrapped A8 of the two additive wave shaders.

    Aurora wraps an unclamped PREV *before* testing coverage (tev_overflow_f32).
    A saturated alpha would instead make a large patch of water fully bright.
    Compute each period in a separate draw with the same RGB and no Z writes.
    """
    if len(material['stages'])!=2 or len(bindings)!=2:
        return []
    a,b=material['stages']
    if [q['coordinate'] for q in bindings]!=[0,1] or any(
            q['texture_swap'][3]!=3 for q in (a,b)):
        return []
    if len(record['stages'])!=3 or record.get('buffer_alpha_mask'):
        return []
    def op(fn, *args, scale=0, byte=None):
        inputs=[arg.strip('!') for arg in args]
        operands=['oneMinusAlpha' if arg.startswith('!') else 'alpha' for arg in args]
        return fn,inputs+['primary']*(3-len(args)),operands+['alpha']*(3-len(args)),scale,byte
    def make(seq, compare, ref, save=None):
        stages=[]
        for i,(fn,inputs,operands,scale,byte) in enumerate(seq):
            if i<len(record['stages']):
                s=dict(record['stages'][i])
            else:
                s=dict(rgb_function='replace',rgb=['previous','primary','primary'],
                       rgb_operand=['color']*3,rgb_scale=0,constant=0xffffffff)
            if byte is not None:
                if s.get('constant_bindings',[0]*4)[3]:
                    raise ValueError('Live alpha shares the wave threshold constant')
                s['constant']=(s['constant']&0xffffff)|(byte<<24)
            s.update(alpha_function=fn,alpha=inputs,alpha_operand=operands,alpha_scale=scale)
            stages.append(s)
        result=dict(record,stages=stages,alpha=compare,alpha_reference=ref)
        if save is not None:result['buffer_alpha_mask']=1<<save
        return result
    def high(seq,threshold):
        # d measures distance to the next wrap. d == 0 rejects
        # everything beyond the interval. Otherwise 128*d saturates,
        # and the stored distance recovers the descending ramp.
        save=len(seq)-1
        gain=op('add','previous','previous',scale=2)
        return make([*seq,gain,gain,op('addMultiply','previous','previous','!buffer')],
                    'greaterEqual',threshold,save)
    p=op('modulate','texture0','texture1')
    keep=op('replace','previous')
    if (a['alpha']==(7,7,7,4) and a['alpha_op']==(0,0,0,1,0)
            and b['alpha']==(7,4,0,4) and b['alpha_op']==(0,0,1,0,0)):
        # v = B + A*B. Shift v into each 128-byte interval before
        # doubling. The inverted B subtracts 255, hence 129 below.
        v=op('multiplyAdd','texture0','texture1','texture1')
        sub=op('subtract','previous','!texture1')
        return [
            make([p,op('add','texture1','previous',scale=1),keep],'lessEqual',50),
            high([v,op('subtract','constant','previous',scale=1,byte=128)],239),
            make([p,op('addSigned','previous','texture1',scale=1),keep],'lessEqual',50),
            high([p,op('addSigned','previous','texture1'),op('subtract','constant','previous',scale=1,byte=128)],239),
            make([p,sub,op('subtract','previous','constant',scale=1,byte=1)],'lessEqual',50),
            high([p,sub,op('subtract','constant','previous',scale=1,byte=129)],239),
            make([p,sub,op('subtract','previous','constant',scale=1,byte=129)],'lessEqual',50),
        ]
    if (a['alpha']==(7,5,4,7) and a['alpha_op']==(0,0,0,0,0)
            and b['alpha']==(7,0,4,6) and b['alpha_op']==(0,0,0,0,0)
            and b['konst_alpha_selector']==2):
        # 191 + vertex.a * A * B. The low interval begins at 256.
        q=[op('modulate','primary','texture0'),op('modulate','previous','texture1')]
        return [make([*q,op('subtract','previous','constant',byte=65)],'lessEqual',100),
                # One guard byte makes the first out-of-band value (d=1)
                # fail instead of leaking through the 128x gate.
                high([*q,op('subtract','constant','previous',byte=66)],238)]
    return []
