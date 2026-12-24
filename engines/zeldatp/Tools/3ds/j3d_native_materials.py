"""Mac-only MAT3 fragment compiler. No source interpreter on 3DS.

Output is a native fragment template, not a complete original material instance.
Normalized native combiner arithmetic is explicit; integer GX equivalence and
source lighting/texgen/fog/animation bindings are not certified by this compiler.
"""
from fractions import Fraction as F
from collections import deque
from functools import lru_cache
from itertools import permutations
import hashlib
from j3d_native_geometry import ALONE,Unsupported,need,vertex_alphas,vertex_colours
from j3d_material_source import materials
from native_material_pack import compile_materials,COMPARE

# Approximations taken while compiling the current material (reported per
# material; each must be shown with pictures before it is accepted).
APPROXIMATIONS=[]
def approximate(reason):
    if reason not in APPROXIMATIONS:APPROXIMATIONS.append(reason)

def const(values):return ('const',tuple(F(x) for x in values))
def is_const(x):return x[0]=='const'
def constant(x,value):return is_const(x) and all(c==value for c in x[1])
def leaf(source,channel):return ('leaf',source,channel,False)
HALF=F(128,255) # GX bias 0.5 and the PICA addSigned offset are both 128.
def bounded(x,cache=None):
    """Value interval of a node. Every emitted native node is clamped."""
    if is_const(x):return min(x[1]),max(x[1])
    if x[0]!='calc':return F(0),F(1)
    cache={} if cache is None else cache
    if id(x) in cache:return cache[id(x)]
    lo,hi=native_range(x[1],[bounded(y,cache) for y in x[2]])
    result=max(F(0),min(F(1),lo*(1<<x[3]))),max(F(0),min(F(1),hi*(1<<x[3])))
    cache[id(x)]=result;return result

def native_range(function,ranges):
    """Unclamped interval of one native combiner function (before scale)."""
    corners=[()]
    for lo,hi in ranges:corners=[c+(v,) for c in corners for v in (lo,hi)]
    def value(v):
        if function=='replace':return v[0]
        if function=='modulate':return v[0]*v[1]
        if function=='add':return v[0]+v[1]
        if function=='subtract':return v[0]-v[1]
        if function=='addSigned':return v[0]+v[1]-HALF
        if function=='interpolate':return v[0]*v[2]+v[1]*(1-v[2])
        if function=='multiplyAdd':return v[0]*v[1]+v[2]
        if function=='addMultiply':return min(F(1),v[0]+v[1])*v[2]
        if function=='dot3':return 12*(v[0]-F(1,2))*(v[1]-F(1,2)) # three channels alike
        raise Unsupported('Native function range')
    # Every function is monotone or bilinear per input: corners bound it.
    values=[value(c) for c in corners];return min(values),max(values)

def invert(x):
    if is_const(x):return const(1-c for c in x[1])
    if x[0]=='leaf':return (*x[:3],not x[3])
    return calc('subtract',(const([1]*3),x))

def calc(function,args,scale=0):
    if function=='modulate':
        if any(constant(x,0) for x in args):return const([0]*len(args[0][1])) if is_const(args[0]) else const([0]*len(args[1][1]))
        if constant(args[0],1):return scaled(args[1],scale)
        if constant(args[1],1):return scaled(args[0],scale)
    if function=='add':
        # A*x + B*(1-x) fits one normalized interpolation. Both inputs
        # must be unscaled products with the same complementary factor.
        if all(v[:2]==('calc','modulate') and v[3]==0 for v in args):
            (a,x),(b,y)=args[0][2],args[1][2]
            if x[0]=='leaf' and y==invert(x):
                return ('calc','interpolate',(a,b,x),scale)
        if constant(args[0],0):return scaled(args[1],scale)
        if constant(args[1],0):return scaled(args[0],scale)
    if function=='subtract' and constant(args[1],0):return scaled(args[0],scale)
    if len(args)==2 and function in ('modulate','add','subtract','addSigned') and all(is_const(x) for x in args):
        values=[]
        for a,b in zip(args[0][1],args[1][1]):values.append(a*b if function=='modulate' else a+b if function=='add' else a+b-HALF if function=='addSigned' else a-b)
        return const(max(F(0),min(F(1),v*(1<<scale))) for v in values)
    return ('calc',function,tuple(args),scale)

def scaled(x,scale):
    if not scale:return x
    if is_const(x):return const(max(F(0),min(F(1),c*(1<<scale))) for c in x[1])
    if x[0]=='calc' and not x[3]:return (*x[:3],scale)
    return ('calc','replace',(x,),scale)

def mix(a,b,c):
    if a is b or (a[0]==b[0] and a[0] in ('const','leaf') and a==b):return a
    if constant(c,0):return a
    if constant(c,1):return b
    if constant(a,0):return calc('modulate',(b,c))
    if constant(b,0):return calc('modulate',(a,invert(c)))
    if binary(c) and not (is_const(a) and is_const(b)):return select(a,b,c)
    if is_const(a) and is_const(b):
        delta=[y-x for x,y in zip(a[1],b[1])]
        if all(x>=0 for x in delta):return calc('add',(a,calc('modulate',(const(delta),c))))
        if all(x<=0 for x in delta):return calc('subtract',(a,calc('modulate',(const(-x for x in delta),c))))
    return ('calc','interpolate',(b,a,c),0)

def colorize(x,cache=None):
    cache={} if cache is None else cache
    if id(x) in cache:return cache[id(x)]
    result=const([x[1][0]]*3) if is_const(x) else x if x[0]=='leaf' else ('calc',x[1],tuple(colorize(y,cache) for y in x[2]),x[3])
    cache[id(x)]=result;return result

def raw_range(function,args):
    return native_range(function,[bounded(x) for x in args])

def pick(x,channel,cache=None):
    """Broadcast one channel of a colour expression. Every native function
    except dot3 works per channel, so the pick moves down to the leaves."""
    cache={} if cache is None else cache
    if id(x) in cache:return cache[id(x)]
    index={'red':0,'green':1,'blue':2}[channel]
    if is_const(x):result=const([x[1][index] if len(x[1])==3 else x[1][0]]*3)
    elif x[0]=='leaf':result=(x[0],x[1],channel,x[3]) if x[2]=='color' else x
    else:
        need(x[1]!='dot3','Picked dot3 channel')
        result=('calc',x[1],tuple(pick(y,channel,cache) for y in x[2]),x[3])
    cache[id(x)]=result;return result

# Signed TEV registers (GX s10). Native parameter vectors 8-16 carry the
# producer's raw register n as its low byte (8+n, the A/B/C inputs: GX keeps
# only those 8 bits), its positive part (11+n) and its negative part (14+n).
def signed_register(x):return x[0]=='leaf' and x[1][0]=='register'
def register_form(x,form):return ('leaf',('parameter',[8,11,14][form]+x[1][1]),x[2],x[3])
def wrapped(x):return register_form(x,0) if signed_register(x) else x

def signed_sum(d,value,op,scale):
    """d +- value with d = P - N (P*N = 0): clamp(s*(clamp(value+P)-N))
    equals the single GX clamp channel by channel. For d - value the
    positive part saturates at 255 first: exact only while d <= 255 (no
    game material subtracts from a signed register)."""
    positive,negative=register_form(d,1),register_form(d,2)
    if op==1:approximate('Signed register above 255 saturates before a subtraction')
    inner=calc('add',(value,positive)) if op==0 else calc('subtract',(positive,value))
    return calc('subtract',(inner,negative),scale)

def signed_half(d,value,op,n):
    """clamp((d +- value)/2) with d = P - N (P*N = 0, both parts bytes).
    d + value: N > 0 leaves clamp(value-N)/2 (P = 0); N = 0 leaves
    (value+P)/2, which never passes 1. One subtraction, then the halving
    lerp of halve() with P: both cases at once, within half a byte.
    d - value: clamp(P-value) less N, then halved (P > 0 or N > 0, never
    both: either term is zero). A register above 255 has a saturated
    positive part, so its sum is halved from 1: approximate."""
    positive,negative=register_form(d,1),register_form(d,2)
    if op==0:return halve(positive,calc('subtract',(value,negative)),F(0),n)
    return calc('modulate',(calc('subtract',(calc('subtract',(positive,value)),negative)),const([HALF]*n)))

# crossed_pass sets it: a compare with a halved value doubles its other side.
DOUBLED=[False]
def doubled(a,b):
    """a > x/2 + v, where b is what halve makes of x and a constant, as
    2(a - v) > x or a > v + 1/2 (None for another b). The lane of x is spared
    two stages, the half and the sum; both sides of a are grey and fit in the
    other lane. The second test is for the bytes whose double saturates: a
    full x (water that is white in both images) would not be under them.
    A byte more in a is two in its double: 4*4*8*2 = 256, exact as greater."""
    if b[0]!='calc' or b[1]!='add' or b[3] or len(b[2])!=2 or not is_const(b[2][1]):return None
    half,v=b[2]
    if half[0]!='calc' or half[1]!='modulate' or half[3] or not constant(half[2][1],HALF):return None
    low=[F(int(c*255),255) for c in v[1]] # GX drops the last bit of its half.
    twice=calc('subtract',(a,const(low)),1)
    full=calc('subtract',(a,const(c+F(127,255) for c in low)),2)
    step=calc('add',(calc('subtract',(twice,half[2][0]),2),full),2)
    return ('calc','add',(step,step),2)

# Compare step precision: 4 is exact for 8-bit inputs (a difference of one
# byte reaches 1); 3 and 2 are the coarser ramps tried over the stage budget.
COMPARE_GAIN=[4]
def greater(a,b):
    """(a > b) as 0 or 1. subtract x4 gives 4d; each add(p, p) x4 stage
    multiplies by 8 (the native add saturates at 1 before the scale, so a
    saturated p stays saturated): 4*8*8 = 256 >= 255 in three stages, where
    x4 stages alone need four. Exact for every byte difference."""
    # The retry levels never take more stages nor give a coarser ramp than
    # x4 stages did (4: 4 stages, 3: 3 stages, 2: 2 stages, 16 levels).
    doublings={4:2,3:2,2:1}[COMPARE_GAIN[0]]
    step=doubled(a,b) if DOUBLED[0] else None
    if step is not None:return step
    step=calc('subtract',(a,b),2)
    for _ in range(doublings):step=('calc','add',(step,step),2)
    levels=4*8**doublings
    if levels<255:approximate(f'TEV compare as a {levels}-level ramp')
    return step

def compare_gain(x,cache=None):
    """Lower bound of the factor a compare chain applies to the byte
    difference it starts from (0 when x is not such a chain)."""
    if x[0]!='calc':return 0
    function,args,scale=x[1:]
    if function=='subtract' and len(args)==2 and all(a[0]!='calc' for a in args):return 1<<scale
    if function=='replace' and len(args)==1:return (1<<scale)*compare_gain(args[0])
    if function=='add' and len(args)==2 and args[0] is args[1]:return (2<<scale)*compare_gain(args[0])
    if function=='add' and len(args)==2 and all(a[0]=='calc' and a[1]=='subtract' and len(a[2])==2 for a in args):
        # |a-b| from two clamped subtractions: one of them is zero.
        (p,q),(r,t)=args[0][2],args[1][2]
        if p==t and q==r and args[0][3]==args[1][3]:return (1<<scale)*compare_gain(args[0])
    return 0

def binary(x):
    """True when every channel of x is exactly 0 or 1: a full compare step,
    its complement, or a 0/1 constant."""
    if is_const(x):return all(c in (0,1) for c in x[1])
    if x[0]!='calc':return False
    if x[1]=='subtract' and len(x[2])==2 and constant(x[2][0],1) and not x[3]:return binary(x[2][1])
    return compare_gain(x)>=255

# crossed_pass sets it: the two sides of a choice are worked out apart.
APART=[False]
def select(a,b,c):
    """GX a*(1-c)+b*c for a 0/1 selector c: exactly a or b. When a and b
    are the same calculation except one operand, the choice moves into that
    operand, so the rest is computed once (fewer stages and temporaries).
    Not with APART: while the alpha lane makes the selector, the colour lane
    has the time for both sides, and nothing waits behind the choice."""
    if a==b:return a
    if not APART[0] and a[0]=='calc' and b[0]=='calc' and a[1]==b[1] and a[3]==b[3] and len(a[2])==len(b[2]):
        differ=[n for n,(x,y) in enumerate(zip(a[2],b[2])) if x!=y]
        if len(differ)==1:
            n=differ[0];args=list(a[2]);args[n]=select(a[2][n],b[2][n],c)
            return ('calc',a[1],tuple(args),a[3])
    return ('calc','interpolate',(b,a,c),0)

def compare_value(a,b,c,d,op,clamp,alpha):
    # GX compare mode: "d + (a OP b ? c : 0)"; bias and scale are ignored.
    kind,equal=(op>>1)&3,op&1
    a,b,c=wrapped(a),wrapped(b),wrapped(c)
    if alpha and kind!=3:raise Unsupported('Alpha-lane GR16/BGR24/R8 TEV compare needs native lowering')
    if not alpha and kind in (1,2):raise Unsupported('GR16/BGR24 TEV compare needs native lowering')
    for value in (a,b,c,d):
        lo,hi=bounded(value)
        if lo<0 or hi>1:raise Unsupported('Signed/out-of-byte TEV input requires native wrap lowering')
    if signed_register(d):
        if not clamp:approximate('Unclamped TEV intermediate clamped')
        d=('signed',d)
    if not alpha and kind==0:a,b=pick(a,'red'),pick(b,'red') # R8: red decides all channels
    if equal:
        if COMPARE_GAIN[0]<4:approximate(f'TEV compare as a {4**COMPARE_GAIN[0]}-level ramp')
        differ=calc('add',(calc('subtract',(a,b),2),calc('subtract',(b,a),2)),2)
        for _ in range(COMPARE_GAIN[0]-2):differ=scaled(differ,2)
        step=invert(differ)
    else:step=greater(a,b)
    if d[0]=='signed':return signed_sum(d[1],calc('modulate',(step,c)),0,0)
    result=calc('add',(d,calc('modulate',(step,c))))
    if not clamp:
        lo,hi=bounded(d);_,top=bounded(c)
        if lo<0 or hi+top>1:approximate('Unclamped TEV intermediate clamped')
    return result

def halve(d,x,offset,n):
    """(d+x)/2+offset clamped once, as GX scale 1/2. The PICA half is 128/255:
    each result differs from the exact half by at most half a byte."""
    if is_const(d) and is_const(x):return const(max(F(0),min(F(1),(p+q)/2+offset)) for p,q in zip(d[1],x[1]))
    if is_const(x):d,x=x,d
    if is_const(d):
        # x*half plus the constant part: x*half+v stays inside 0..1 for every
        # partial sum because the positive part is at most 1/2.
        values=[c/2+offset for c in d[1]]
        result=calc('modulate',(x,const([HALF]*n)))
        if any(v>0 for v in values):result=calc('add',(result,const(max(F(0),v) for v in values)))
        if any(v<0 for v in values):result=calc('subtract',(result,const(max(F(0),-v) for v in values)))
        return result
    result=('calc','interpolate',(d,x,const([HALF]*n)),0)
    if offset>0:result=calc('add',(result,const([offset]*n)))
    if offset<0:result=calc('subtract',(result,const([-offset]*n)))
    return result

def stage_value(a,b,c,d,operation,alpha=False):
    op,bias,scale,clamp,destination=operation
    if op>=8:
        need(op<16 and destination<4,'Source TEV compare flags')
        return compare_value(a,b,c,d,op,clamp,alpha),destination
    if op not in (0,1) or bias>2:raise Unsupported('TEV compare/bias/divide scale needs native lowering')
    need(clamp in (0,1) and destination<4,'Source TEV output flags')
    a,b,c=wrapped(a),wrapped(b),wrapped(c)
    for value in (a,b,c,d):
        lo,hi=bounded(value)
        if lo<0 or hi>1:raise Unsupported('Signed/out-of-byte TEV input requires native wrap lowering')
    body=mix(a,b,c)
    if signed_register(d):
        if bias:raise Unsupported('Signed TEV register with bias needs native lowering')
        if not clamp:approximate('Unclamped TEV intermediate clamped')
        if scale==3:return signed_half(d,body,op,1 if alpha else 3),destination
        return signed_sum(d,body,op,scale),destination
    if not clamp:
        # GX keeps an unclamped intermediate (10-bit signed); the PICA
        # clamps every stage. Proven in range from the operand intervals.
        lo,hi=raw_range('add' if op==0 else 'subtract',(d,body))
        offset=[0,HALF,-HALF][bias];factor=F(1,2) if scale==3 else F(1<<scale)
        if (lo+offset)*factor<0 or (hi+offset)*factor>1:approximate('Unclamped TEV intermediate clamped')
    if scale==3:
        # Halving. Subtraction uses d-x = d+(1-x)-1.
        offset=[F(0),HALF/2,-HALF/2][bias]
        if op==1:body,offset=invert(body),offset-F(1,2)
        return halve(d,body,offset,1 if alpha else 3),destination
    if bias==2:
        if op==0:return calc('addSigned',(d,body),scale),destination
        # d-x-1/2: a negative d-x stays negative after the bias: clamps alike.
        return calc('subtract',(calc('subtract',(d,body)),const([HALF]*(1 if alpha else 3))),scale),destination
    if bias==1:
        if op==1:
            # d-x+1/2 = 1-((1-d)+x-1/2): the complement of a clamped value is
            # the clamp of the complement, so one addSigned stays exact.
            return scaled(invert(calc('addSigned',(invert(d),body))),scale),destination
        # A saturated d+x is >= 1 and stays saturated after the bias.
        return calc('add',(calc('add',(d,body)),const([HALF]*(1 if alpha else 3))),scale),destination
    result=calc('add' if op==0 else 'subtract',(d,body),scale)
    return result,destination

def fuse(expr,cache,changed):
    """Fold a product into the following sum (multiplyAdd) or a sum into the
    following product (addMultiply). Both are single native functions with
    the same clamping as the separate stages: exact, one stage shorter."""
    if id(expr) in cache:return cache[id(expr)]
    if expr[0]!='calc':cache[id(expr)]=expr;return expr
    fn,args,scale=expr[1],tuple(fuse(a,cache,changed) for a in expr[2]),expr[3]
    result=('calc',fn,args,scale)
    if len(args)==2 and fn in ('add','modulate'):
        inner='modulate' if fn=='add' else 'add'
        for i in (0,1):
            m,o=args[i],args[1-i]
            if m[0]=='calc' and m[1]==inner and m[3]==0 and len(m[2])==2:
                result=('calc','multiplyAdd' if fn=='add' else 'addMultiply',(m[2][0],m[2][1],o),scale);changed.append(True);break
    cache[id(expr)]=result;return result

def len_of(x):
    # Channels of an expression: constants carry them; leaves and calculations
    # take them from their first constant or default to colour (3).
    if is_const(x):return len(x[1])
    if x[0]=='leaf':return 1 if x[2] in ('alpha','red','green','blue') else 3
    for y in x[2]:
        return len_of(y)
    return 3

# The cliffs of the fishing hole: {sha256 of the model: material numbers}. The
# game puts black in their konst 0 before every draw (d_a_bg.cpp, MA00_Gake)
# and nothing else writes it: a constant, which spares them a stage.
BLACK_KONST0={'e1369ab90f2f456aafbb4eb13d177eb883a51f4306d30fae088071e99115b521':(0,1), # F_SP127 R00
              'b5ec8a5a27c3e83e8839280f918a69d42f25abf8a5259553a3f4570d02bc04ca':(0,1)} # R_SP127 R00

def konst(material,selector,alpha,parameterized=False):
    # native_barrier.castle: only the fade moves while the game runs.
    if material.get('indirect_baked') and selector!=30:parameterized=False
    if material.get('black_konst0') and (selector in (16,20,24) or selector==12 and not alpha):return const([0]*(1 if alpha else 3))
    if 0<=selector<8:
        # Match the game's normalized UNORM8 material policy. Round half up
        # before folding expressions, just like the explicit HALF input.
        byte=((8-selector)*255+4)//8
        return const([F(byte,255)]*(1 if alpha else 3))
    if not alpha and 12<=selector<=15:
        if parameterized:return leaf(('parameter',3+selector-12),'color')
        return const(F(c,255) for c in material['konst'][selector-12][:3])
    if 16<=selector<=31:
        if parameterized:return leaf(('parameter',3+(selector-16)%4),['red','green','blue','alpha'][(selector-16)//4])
        value=F(material['konst'][(selector-16)%4][(selector-16)//4],255)
        return const([value] if alpha else [value]*3)
    raise Unsupported('Source konst selector')

def swizzled(source,mapping,alpha,known=(None,)*4,carried=False):
    """known: the bytes of this source that are one number in every vertex.
    carried: the vertices hold their alpha as their colour (fog_in_one_draw)."""
    channels=tuple(mapping[3:] if alpha else mapping[:3])
    if all(known[c] is not None for c in channels):return const(F(known[c],255) for c in channels)
    if carried:
        if set(channels)!={3}:raise Unsupported('The colour of the vertices is in use')
        return leaf(source,'red')
    if not alpha and channels==(0,1,2):return leaf(source,'color')
    if len(set(channels))==1:return leaf(source,['red','green','blue','alpha'][channels[0]])
    raise Unsupported('RGB swap permutation needs native texture/combiner conversion')

def expressions(material,parameterized=False):
    if parameterized and not material.get('indirect_baked'):
        # A register whose file value leaves 0..255 stays a signed GX value:
        # its leaves are lowered per operand position in stage_value.
        # setWaterDropColor writes a signed C1 after the bank is built.
        # The single-stage clothing shader adds it before the 4x scale.
        # Keep the ordinary unsigned path for materials without this term.
        stages=material['stages']
        wet=len(stages)==1 and stages[0]['rgb']==(14,8,10,4) and stages[0]['rgb_op']==(0,0,2,1,0)
        def source(n):
            if (wet and n==1) or any(not 0<=c<=255 for c in material['registers'][n]):
                return ('register',n)
            return ('parameter',n)
        rgb=[None]+[leaf(source(n),'color') for n in range(3)]
        alpha=[None]+[leaf(source(n),'alpha') for n in range(3)]
    else:
        rgb=[None]+[const(F(c,255) for c in r[:3]) for r in material['registers'][:3]]
        alpha=[None]+[const([F(r[3],255)]) for r in material['registers'][:3]]
    for stage_index,stage in enumerate(material['stages']):
        slot=stage['texture_slot'];coord=stage['coordinate']
        image=material['textures'][slot] if slot<8 else None
        tex=('texture',image,coord)
        raster=('primary',stage['raster']);vertices=(material.get('vertices',(None,)*4),material.get('alpha_as_colour',False)) if stage['raster']==4 else ()
        def argument(code,is_alpha):
            if stage.get('factor') and code in ((4,) if is_alpha else (8,9)):
                # The clouds read through the maze: three products of two images (native_barrier.castle).
                if is_alpha:raise Unsupported('Products of two images in the alpha lane')
                return calc('dot3',(leaf(tex,'color'),leaf(('texture',*stage['factor']),'color')))
            if is_alpha:
                if code<4:
                    if alpha[code] is None:raise Unsupported('Initial PREV alpha is not defined by the material')
                    return alpha[code]
                if code==4:return swizzled(tex,stage['texture_swap'],True)
                if code==5 and parameterized and material.get('material_alpha') and stage['raster']==4 and stage['raster_swap'][3]==3:
                    return leaf(('parameter',7),'alpha')
                if code==5:return swizzled(raster,stage['raster_swap'],True,*vertices)
                if code==6:return konst(material,stage['konst_alpha_selector'],True,parameterized)
                need(code==7,'Source alpha argument');return const([0])
            if code<8:
                register=code//2;value=alpha[register] if code%2 else rgb[register]
                if value is None:raise Unsupported('Initial PREV color is not defined by the material')
                return colorize(value) if code%2 else value
            if code in (8,9):return swizzled(tex,stage['texture_swap'],code==9)
            if code in (10,11):return swizzled(raster,stage['raster_swap'],code==11,*vertices)
            if code==12:return const([1]*3)
            if code==13:return const([F(128,255)]*3)
            if code==14:return konst(material,stage['konst_color_selector'],False,parameterized)
            need(code==15,'Source color argument');return const([0]*3)
        # Both lanes read the same pre-stage register state.
        color,cd=stage_value(*(argument(x,False) for x in stage['rgb']),stage['rgb_op'],False)
        alpha_op=stage['alpha_op']
        # Saturating the penultimate sum is exact when its sole reader is
        # the additive D of the final saturated sum. The other operands are
        # normalized and nonnegative. A/B/C or cross-lane reads could wrap.
        if stage_index+1==len(material['stages']) and tuple(alpha_op)==(0,0,0,0,0):
            # Normalized target policy: the final nonnegative alpha sum
            # saturates when written. No later operation can read its bits.
            alpha_op=(0,0,0,1,0)
        if stage_index+2==len(material['stages']) and tuple(alpha_op)==(0,0,0,0,0):
            last=material['stages'][-1]
            if (last['alpha'][3]==0 and 0 not in last['alpha'][:3] and 1 not in last['rgb']
                    and tuple(last['alpha_op']) in ((0,0,0,1,0),(0,0,0,0,0))):
                alpha_op=(0,0,0,1,0)
        av,ad=stage_value(*(argument(x,True) for x in stage['alpha']),alpha_op,True)
        rgb[cd],alpha[ad]=color,av
    if rgb[0] is None or alpha[0] is None:raise Unsupported('Final PREV result undefined')
    return rgb[0],alpha[0]

def texture_sources(expr,found,seen=None):
    seen=set() if seen is None else seen
    if id(expr) in seen:return
    seen.add(id(expr))
    if len(seen)>1024:raise Unsupported('Native expression work bound exceeded')
    if expr[0]=='leaf':
        source=expr[1]
        if source[0]=='texture':found.add(source[1:])
        elif source[0]!='parameter' and source!=('primary',4):raise Unsupported('Raster channel requires another native vertex/lighting output')
    elif expr[0]=='calc':
        for child in expr[2]:texture_sources(child,found,seen)

def complemented(x):
    """X when x is 1 - X (invert of a calculation), else None."""
    if x[0]=='calc' and x[1]=='subtract' and not x[3] and len(x[2])==2 and constant(x[2][0],1) and x[2][1][0]=='calc':return x[2][1]
    return None

def stored(arg,storage):
    """(register, complement) when arg is a stored value or its complement:
    the native oneMinus operand reads 1 - x exactly. The register is a name,
    or (name, channel) for a value the other lane keeps (crossed_lanes)."""
    if id(arg) in storage:return storage[id(arg)],False
    inner=complemented(arg)
    if inner is not None and id(inner) in storage:return storage[id(inner)],True
    return None

BLOCKED=object() # The colour lane may not use the constant's alpha byte.

def scalar_spec(spec):
    """The one-byte form of a constant spec whose three channels agree."""
    kind,values=spec
    return (kind,values[:1]) if len(values)==3 and len(set(values))==1 else None

def native_instruction(fn,args,scale,units,alpha,storage,alpha_slot=BLOCKED):
    """One native combiner lane. alpha_slot (colour lane only): BLOCKED, or
    the alpha lane's constant spec at this stage (None when it has none).
    A second distinct constant whose three channels agree may then sit in
    the stage constant's alpha byte, read with the alpha operand."""
    sources=[];operands=[];specs=[]
    for arg in args:
        spec=None
        if stored(arg,storage):
            (source,complement),channel=stored(arg,storage),'alpha' if alpha else 'color'
            if type(source) is tuple:source,channel=source
        elif is_const(arg):
            spec=('literal',tuple(max(0,min(255,round(c*255))) for c in arg[1]));source,channel,complement='constant','alpha' if alpha else 'color',False
        else:
            need(arg[0]=='leaf','Native expression leaf');native=arg[1]
            channel,complement=arg[2:]
            if alpha and channel=='color':raise Unsupported('Vector value used as scalar alpha')
            if native[0]=='parameter':
                channels=(0,1,2) if channel=='color' else ({'red':0,'green':1,'blue':2,'alpha':3}[channel],)*(1 if alpha else 3)
                spec=('parameter',tuple(1+native[1]*4+c for c in channels));source,channel='constant','alpha' if alpha else 'color'
            else:source='primary' if native[0]=='primary' else 'texture'+str(units[native[1:]])
        sources.append(source);operands.append([channel,complement]);specs.append(spec)
    distinct=list(dict.fromkeys(x for x in specs if x is not None))
    spare=None
    if len(distinct)>1:
        if alpha or alpha_slot is BLOCKED or len(distinct)>2:raise Unsupported('Two distinct constants need native constant scheduling')
        for candidate in reversed(distinct):
            byte=scalar_spec(candidate)
            if byte is not None and alpha_slot in (None,byte):spare=candidate;break
        if spare is None:raise Unsupported('Two distinct constants need native constant scheduling')
        for n,x in enumerate(specs):
            if x==spare:operands[n][0]='alpha'
        distinct.remove(spare)
    main=distinct[0] if distinct else None
    item={'sources':sources+['primary']*(3-len(sources)),
          'operands':[('oneMinus'+c[0].upper()+c[1:]) if k else c for c,k in operands]+['alpha' if alpha else 'color']*(3-len(operands)),
          'function':fn,'scale':scale,'constant':main[1] if main and main[0]=='literal' else None,
          'binding':main[1] if main and main[0]=='parameter' else None,'spec':main}
    if spare is not None:item['constant_alpha']=scalar_spec(spare)
    return item

def starved(item,stage):
    """A sum the PICA gets wrong: after the first stage only two of three
    operands may come from outside the combiners (vertex colour, textures); in
    the third's place it reads the previous stage's colour. Measured on the
    console with every kind of stage (tev_probe.py, INVARIANTS I-PICA-65); an
    alpha sum of three has no measurement and is kept to the same."""
    sources=set(item['sources'])
    return bool(stage) and item['function'] in ('interpolate','multiplyAdd','addMultiply') and len(sources)>1 and not sources&{'constant','previous','buffer'}

def slot_at(slots,stage):
    """The alpha lane's constant spec at a stage for the colour lane (None
    past its end), or BLOCKED when the alpha byte may not be shared."""
    if slots is None:return BLOCKED
    return slots[stage] if stage<len(slots) else None

def schedule(expr,units,alpha=False,slots=None):
    result=[]
    def emit(node):
        if node[0]=='calc':
            fn,args,scale=node[1:];complex_nodes={id(arg):arg for arg in args if arg[0]=='calc'}
            if len(complex_nodes)>1:raise Unsupported('Branched TEV expression needs native temporary allocation')
            previous=next(iter(complex_nodes.values()),None)
            if previous is not None:emit(previous)
        else:fn,args,scale,previous='replace',(node,),0,None
        item=native_instruction(fn,args,scale,units,alpha,{id(previous):'previous'} if previous is not None else {},slot_at(slots,len(result)))
        if starved(item,len(result)):raise Unsupported('Three outside operands need the first native stage')
        result.append(item)
    emit(expr);return result

def schedule_buffer(expr,units,alpha=False,slots=None,outside=()):
    """Bounded Mac-only allocation of PREVIOUS and the delayed native buffer.

    A mask bit for stage k stores its output for stage k+2, not k+1.
    Stage0's buffer input is not used, nor is the authored initial buffer.
    This generates fixed descriptors; no search/graph crosses the runtime ABI.
    outside: (node, stage, last) for each value the alpha lane computes: in
    PREVIOUS alpha at that stage and in the buffer's alpha from the next stage
    to the last one (none when last is the stage itself).
    """
    nodes=[];seen={} # Node: its number, for all this expression is made of.
    def collect(node):
        if id(node) in seen or any(node is value[0] for value in outside):return
        seen[id(node)]=len(seen)
        if len(seen)>1024:raise Unsupported('Native expression work bound exceeded')
        if node[0]=='calc':
            for child in node[2]:collect(child)
        if node[0] in ('calc','const') or node[0]=='leaf' and node[1][0]=='parameter' or node is expr:nodes.append(node)
        shape.append((seen[id(node)],node[1],tuple(seen.get(id(x),-1-next((n for n,value in enumerate(outside) if x is value[0]),0)) for x in node[2]),node[3]) if node[0]=='calc' else (seen[id(node)],node))
    shape=[];collect(expr)
    # Models share materials, and one is tried in several ways: an answer holds for every expression of the same shape.
    key=(tuple(shape),tuple(sorted(units.items())),alpha,None if slots is None else tuple(slots),tuple(value[1:] for value in outside))
    if key not in SCHEDULES:
        try:SCHEDULES[key]=search_buffer(expr,nodes,units,alpha,slots,outside)
        except Unsupported as error:SCHEDULES[key]=str(error)
    found=SCHEDULES[key]
    if type(found) is str:raise Unsupported(found)
    return [dict(item,sources=list(item['sources']),operands=[list(x) if type(x) is list else x for x in item['operands']]) for item in found]

SCHEDULES={}

def search_buffer(expr,nodes,units,alpha,slots,outside):
    if len(nodes)>64:raise Unsupported('Native temporary node budget exceeded')
    root=next(n for n,node in enumerate(nodes) if node is expr)
    def ways(depth,previous,buffer):
        """(node, its stage) for all that this stage can compute from what is stored."""
        storage={}
        if buffer>=0:storage[id(nodes[buffer])]='buffer'
        if previous>=0:storage[id(nodes[previous])]='previous'
        for value,stage,last in outside:
            if depth==stage:storage[id(value)]=('previous','alpha')
            elif stage<depth<=last:storage[id(value)]=('buffer','alpha')
        slot=slot_at(slots,depth);out=[]
        for index,node in enumerate(nodes):
            if node[0]=='calc':
                fn,args,scale=node[1:]
                if any(arg[0]=='calc' and not stored(arg,storage) for arg in args):continue
            else:fn,args,scale='replace',(node,),0
            where=index,slot,*(stored(arg,storage) for arg in args)
            if where not in made:
                try:made[where]=native_instruction(fn,args,scale,units,alpha,storage,slot)
                except Unsupported:made[where]=None # A second distinct constant may need its own load.
            item=made[where]
            if item and not starved(item,depth):out.append((index,item))
        return out
    made={};known={}
    queue=deque([(0,-1,-1,-1,None)])
    visited={(0,-1,-1,-1)}
    while queue:
        depth,previous,buffer,pending,path=queue.popleft()
        if previous==root:
            sequence=[]
            while path:path,item,update=path;sequence.append(dict(item,buffer_update=update))
            return sequence[::-1]
        if depth==6:continue
        # What the other lane has or leaves free differs from stage to stage.
        place=(depth if slots is not None or outside else min(depth,1)),previous,buffer
        if place not in known:known[place]=ways(depth,previous,buffer)
        for index,item in known[place]:
            for update in (False,True) if depth<4 else (False,):
                # At the next stage the old pending value becomes visible;
                # this stage's new store is pending for one further stage.
                state=(depth+1,index,pending,index if update else pending)
                if state in visited:continue
                visited.add(state)
                if len(visited)>20000:raise Unsupported('Native temporary search budget exceeded')
                queue.append((*state,(path,item,update)))
    raise Unsupported('Native temporary allocation exceeds six stages')

def native_schedule(expr,units,alpha,allow_temporaries,slots=None):
    try:return schedule(expr,units,alpha,slots)
    except Unsupported as error:
        if not allow_temporaries or str(error) not in ('Branched TEV expression needs native temporary allocation','Two distinct constants need native constant scheduling','Three outside operands need the first native stage'):raise
        return schedule_buffer(expr,units,alpha,slots)

def lane_program(expr,units,alpha,allow_temporaries,slots=None,limit=6):
    """The source expression first (unchanged output where it already fits),
    then the fused one (multiplyAdd/addMultiply), which saves stages."""
    changed=[];candidates=[expr];fused=fuse(expr,{},changed)
    if changed:candidates.append(fused)
    error=None
    for candidate in candidates:
        try:sequence=native_schedule(candidate,units,alpha,allow_temporaries,slots)
        except Unsupported as failure:
            error=error or failure;continue
        if len(sequence)<=limit:return sequence
        error=error or Unsupported('Native combiner stage budget exceeded')
    raise error

def one_channel(x,cache=None):
    """The alpha-lane copy of a grey colour expression (all three channels
    equal by construction), or None."""
    cache={} if cache is None else cache
    if id(x) in cache:return cache[id(x)]
    if is_const(x):result=const(x[1][:1]) if len(set(x[1]))==1 else None
    elif x[0]=='leaf':result=x if x[2]!='color' else None
    else:
        args=[one_channel(y,cache) for y in x[2]] if x[1]!='dot3' else [None]
        result=('calc',x[1],tuple(args),x[3]) if all(a is not None for a in args) else None
    cache[id(x)]=result;return result

def crossed_lanes(color,alpha,units,limit,steps=1):
    """Both lanes of a pass whose colour multiplies or selects by grey steps
    (a compare ramp takes three stages): the alpha lane computes the steps
    first, one after the other, the colour lane reads them back through the
    alpha operand and meanwhile works on its other operands; the alpha
    expression follows in the alpha lane. None when no such program fits the
    stage limit. Every stage is the same arithmetic as in one lane, so nothing
    is approximated."""
    best=None
    try:last=lane_program(alpha,units,True,True,limit=limit)
    except Unsupported:return None
    for expr in (color,fuse(color,{},[])):
        programs=[]
        for grey in calc_nodes(expr,[]):
            single=None if grey is expr else one_channel(grey)
            if single is None:continue
            try:program=lane_program(single,units,True,True,limit=limit)
            except Unsupported:continue
            if len(program)+len(last)<=limit:programs.append((grey,program))
        for chosen in permutations(programs,steps):
            if sum(len(program) for _,program in chosen)+len(last)>limit:continue
            if any(a is not b and any(node is b for node in calc_nodes(a,[])) for a,_ in chosen for b,_ in chosen):continue
            lane=[item for _,program in chosen for item in program]+last;end=0;outside=[];ends=[]
            for grey,program in chosen:
                end+=len(program);ends.append(end)
            for n,(grey,_) in enumerate(chosen):
                # The buffer keeps a step until the next one replaces it,
                # unless what follows in the alpha lane needs the buffer.
                held=ends[n]<=4 and not any(item.get('buffer_update') for item in lane[ends[n]:])
                outside.append((grey,ends[n],(ends[n+1] if n+1<len(ends) else limit) if held else ends[n]))
            try:rgb=schedule_buffer(expr,units,False,[item['spec'] for item in lane],outside)
            except Unsupported:continue
            alp=list(lane)
            for _,stage,until in outside:
                if any(source=='buffer' and operand in ('alpha','oneMinusAlpha') for item in rgb[stage+1:until+1] for source,operand in zip(item['sources'],item['operands'])):
                    alp[stage-1]=dict(alp[stage-1],buffer_update=True)
            count=max(len(rgb),len(alp))
            if count<=limit and (best is None or count<best[0]):best=count,rgb,alp
    return best and best[1:]

def crossed_pass(material,parameterized,before):
    """(bindings, rgb, alp) of a whole material whose compare steps run in the
    alpha lane (crossed_lanes): exact steps first, also against twice the value
    (doubled) or with both sides of the choice worked out (APART), then the
    32-level ramp of compare_lanes; one step, then two. A fogged material keeps
    the stage and the input its exact fog needs; an opaque one may also use all
    six stages, exact, and take its fog by the second draw that several passes
    need as well. Refuses when nothing fits one pass."""
    states=material['states'];fogged=bool(states['fog'][0] or states['fog'][1])
    opaque=states['blend'][0]==0 and tuple(states['depth'][:3])==(1,3,1) and alpha_test(states['alpha'])[0]=='always' # fog_mode.hpp fogOverlayExact
    forms=[(4,False,False),(4,True,False),(4,False,True),(2,False,False)]
    tries=[(5 if fogged else 6,*form) for form in forms]+[(6,*form) for form in forms[:3] if fogged and opaque]
    try:
        for limit,COMPARE_GAIN[0],DOUBLED[0],APART[0] in tries:
            APPROXIMATIONS[:]=before
            color,alpha=expressions(material,parameterized)
            bindings,units=native_bindings(material,(color,alpha))
            for steps in (1,2):
                lanes=crossed_lanes(color,alpha,units,limit,steps)
                if lanes and (not fogged or limit==6 or exact_fog(native_stages(*lanes),bindings)):return (bindings,*lanes)
    finally:COMPARE_GAIN[0]=4;DOUBLED[0]=APART[0]=False
    raise Unsupported('Native combiner stage budget exceeded')

# Scheduling failures that a cheaper compare ramp can avoid.
BUDGET_ERRORS=('Native combiner stage budget exceeded','Native temporary allocation exceeds six stages','Native temporary search budget exceeded','Native temporary node budget exceeded')

def compare_lanes(material,color,alpha,units,parameterized,allow_native_temporaries):
    """Schedule both lanes. Compare steps are exact first (x256); a material
    over the stage budget retries with coarser ramps (equal compares x64,
    then x16; greater compares stay exact, then x32)."""
    compares=any(stage[lane][0]>=8 for stage in material['stages'] for lane in ('rgb_op','alpha_op'))
    kept=list(APPROXIMATIONS)
    for gain in (4,3,2) if compares else (4,):
        try:
            if gain!=4:
                COMPARE_GAIN[0]=gain;APPROXIMATIONS[:]=kept
                color,alpha=expressions(material,parameterized)
            try:return lane_program(color,units,False,allow_native_temporaries),lane_program(alpha,units,True,allow_native_temporaries)
            except Unsupported as first:
                # The colour lane again, now allowed to read a second constant
                # from the alpha byte of stages where the alpha lane has none
                # or the same one (materials that fit before keep their program).
                try:
                    alp=lane_program(alpha,units,True,allow_native_temporaries)
                    return lane_program(color,units,False,allow_native_temporaries,[item['spec'] for item in alp]),alp
                except Unsupported:raise first
        except Unsupported as error:
            if gain==2 or not compares or str(error) not in BUDGET_ERRORS:raise
        finally:COMPARE_GAIN[0]=4

def native_bindings(material,lanes):
    """Texture units of the expressions in lanes (sorted, projected first)."""
    pairs=set()
    for expr in lanes:texture_sources(expr,pairs)
    if len(pairs)>3:raise Unsupported('More than three native texture bindings')
    bindings=[]
    for image,coordinate in pairs:
        if image is None or image==65535 or coordinate>=len(material['generators']):raise Unsupported('Unresolved source texture/coordinate binding')
        generator=material['generators'][coordinate]
        texture_matrix=30<=generator[2]<=57 and generator[2]%3==0
        # MTX3x4 from the position (projection), or from the normal through
        # TEXMTXn (a projected sphere map): unit0 with Q (native projection
        # from the posed position or from the normal).
        projective=generator[0]==0 and (generator[1]==0 or (generator[1]==1 and texture_matrix))
        # MTX2x4 from the normal through TEXMTXn: environment maps. The
        # game producer supplies the matrices (INVARIANTS I-PICA-43).
        environment=generator[0]==1 and generator[1]==1 and texture_matrix
        # SRTG from COLOR0: (S,T) = lit color (R,G), no matrix (lighting
        # ramps). The native vertex program feeds its lit color.
        color_ramp=generator[0]==10 and generator[1]==19
        if not projective and not environment and not color_ramp and not (generator[0]==1 and 4<=generator[1]<=6):raise Unsupported('Source texgen needs another native pipeline')
        bindings.append({'image':image,'coordinate':coordinate,'projective':projective,'source_generator':generator})
    bindings.sort(key=lambda x:(not x['projective'],x['image'],x['coordinate']))
    if sum(b['projective'] for b in bindings)>1:raise Unsupported('Multiple projected bindings require native multipass lowering')
    units={(b['image'],b['coordinate']):n for n,b in enumerate(bindings)}
    return bindings,units

def native_stages(rgb,alp):
    """Stage descriptors of the scheduled colour and alpha lanes."""
    count=max(len(rgb),len(alp))
    if count>6:raise Unsupported('Native combiner stage budget exceeded')
    stages=[]
    for n in range(count):
        stage={};rgba=[255]*4;constantBindings=[0]*4
        for name,sequence in [('rgb',rgb),('alpha',alp)]:
            item=sequence[n] if n<len(sequence) else {'sources':['previous','primary','primary'],'operands':['color' if name=='rgb' else 'alpha']*3,'function':'replace','scale':0,'constant':None}
            stage[name]=item['sources'];stage[name+'_operand']=item['operands'];stage[name+'_function']=item['function'];stage[name+'_scale']=item['scale']
            if item['constant'] is not None:
                if name=='rgb':rgba[:3]=item['constant']
                else:rgba[3]=item['constant'][0]
            if item.get('binding') is not None:
                if name=='rgb':constantBindings[:3]=item['binding']
                else:constantBindings[3]=item['binding'][0]
            if item.get('constant_alpha') is not None:
                # The colour lane's second constant in the alpha byte; the
                # alpha lane at this stage has none or the same (slot_at).
                kind,(value,)=item['constant_alpha']
                other=alp[n].get('spec') if n<len(alp) else None
                need(other in (None,item['constant_alpha']),'Shared constant alpha byte conflict')
                if kind=='literal':rgba[3]=value
                else:constantBindings[3]=value
        stage['constant']=sum(c<<(8*n) for n,c in enumerate(rgba));stages.append(stage)
        if any(constantBindings):stage['constant_bindings']=constantBindings
    return stages

def predicate(code,value,reference):
    need(0<=code<8,'Source comparison')
    return [False,value<reference,value==reference,value<=reference,value>reference,value!=reference,value>=reference,True][code]

ALPHA_TESTS=['never','less','equal','lessEqual','greater','notEqual','greaterEqual','always']
def alpha_test(data):
    a,ra,op,b,rb=data[:5];need(op<4,'Source alpha boolean op')
    truth=0
    for value in range(256):
        x,y=predicate(a,value,ra),predicate(b,value,rb)
        if [x and y,x or y,x!=y,x==y][op]:truth|=1<<value
    names=ALPHA_TESTS
    for code in [7,0,6,4,3,1,2,5]:
        for ref in range(256):
            full=(1<<256)-1;low=(1<<ref)-1;through=(1<<(ref+1))-1;equal=1<<ref
            mask=[0,low,equal,through,full^through,full^equal,full^low,full][code]
            if mask==truth:return names[code],ref
    # An interval (two comparisons) has no single PICA alpha test. Take the
    # single comparison that differs on the fewest alpha values.
    best=None
    for code in range(8):
        for ref in range(256):
            full=(1<<256)-1;low=(1<<ref)-1;through=(1<<(ref+1))-1;equal=1<<ref
            mask=[0,low,equal,through,full^through,full^equal,full^low,full][code]
            wrong=bin(mask^truth).count('1')
            if best is None or wrong<best[0]:best=(wrong,code,ref)
    approximate(f'Alpha interval as one comparison ({best[0]} of 256 values differ)')
    return names[best[1]],best[2]

# Multipass lowering. An opaque, depth-writing material over the one-pass
# limits (three texture units, six stages) is drawn as consecutive passes
# over the same mesh. The first pass is the material as authored (its depth
# state, alpha test and whole alpha expression, no fog); the others run at
# equal depth without depth, alpha or alpha-test effects, and the
# framebuffer blender combines them with the colour already in the target:
#   add        F + P   clamp(clamp(A) + B) = clamp(A + B) for A, B >= 0
#   subtract   F - P   (reverse subtract) clamp(clamp(A - B) - C) = clamp(A - B - C)
#   multiply   F * P   (destination colour times the source)
#   multiply2  F*P+P*F the x2 product; with P = 1 it doubles F, so any scale
#                      applies to the clamped value: clamp(2^s clamp(v)) =
#                      clamp(2^s v)
# The vertex programs compute the position identically in every variant,
# so the passes meet the first pass's depth exactly. Fog is applied once, to
# the composed colour, by the equal-depth fog overlay after the last pass
# (fog_after). A translucent material is never split: its blend would read
# the colour of an unfinished pass.
PASS_ERRORS=('More than three native texture bindings','Multiple projected bindings require native multipass lowering',
             'Two distinct constants need native constant scheduling','Branched TEV expression needs native temporary allocation')+BUDGET_ERRORS
# Passes per material: the plan's uniform material ID keeps the pass index
# in bits 16-18 (model_plan.cpp).
MAX_PASSES=6
PASS_BLEND={'add':('add','one','one'),'subtract':('reverseSubtract','one','one'),
            'multiply':('add','destinationColor','zero'),'multiply2':('add','destinationColor','sourceColor')}

# Intermediate route. A translucent material (or one without depth write)
# cannot split in the target itself: a later pass would blend over the
# colour of an unfinished pass, or find no equal depth to meet. Its passes
# go to the runtime's intermediate RGBA8 colour buffer instead, which shares
# the main depth buffer read-only: every pass tests the authored comparison
# against the same unchanged depth, so all passes cover the same fragments.
# The first pass replaces colour and alpha (no alpha test, no depth write,
# no fog), the others combine colour as above and keep alpha. The composite
# (pass index COMPOSITE_PASS) then draws the same mesh into the main target
# with the authored blend, alpha test, depth state and fog, sampling the
# intermediate colour at its own screen position (renderer.cpp). Exact
# except where the mesh overlaps itself on screen: there the intermediate
# keeps only the last triangle, while GX blends every layer.
COMPOSITE_PASS=7

# Direct route. The intermediate costs two list splits, a copy of the whole
# picture and an extra draw for every part: about 1 ms of GPU time each on the
# console. The light spirits are 30 to 56 such parts, each drawn twice (a
# depth-only pass first): 145 ms a picture with Lanayru in view. A blend by
# source alpha distributes over the sum of the passes, so these go straight
# into the picture:
#   (A+B)*a + D*(1-a) = [A*a + D*(1-a)] + B*a
# The first pass is the authored draw with the colour A. Every later pass adds
# its colour times the same alpha, from the draw's own alpha expression
# ('repeat') or, where a pass has no room for it, from the target's alpha,
# which the first pass then writes ('target'). An alpha that needs passes of
# its own is multiplied together in the target's alpha before the colour
# ('alpha'). Fog mixes towards the fog colour in the first colour pass and
# towards black in the others. Exact, a rounding per pass apart, wherever A+B
# stays within 1; a sum that passes 1 keeps its excess when the draw is also
# translucent or fogged (GX clamps it first). Layers of one part that overlap
# on screen blend pass by pass: the models that rely on it draw their depth
# first or write it.
def need_multipass(material,error):
    """'equal' (passes in the target, equal depth) or 'intermediate'; refuse
    (with the one-pass reason) what passes cannot reproduce."""
    states=material['states'];blend,depth=states['blend'],states['depth']
    if material.get('splash_window') or material.get('motion_code',0) or material.get('phase_atlas') or material.get('cursor_constant'):raise error
    return 'equal' if blend[0]==0 and depth[0] and depth[2] else 'intermediate'

def additive_terms(e,fits,depth=0):
    """Ways to write e as one-pass terms whose clamped running sum is e
    (every term nonnegative; a sum that saturates stays saturated)."""
    out=[[e]] if fits(e) else []
    if e[0]!='calc' or e[3] or depth>3:return out
    fn,args=e[1],e[2]
    if fn=='interpolate':
        # a*c + b*(1-c) never exceeds 1: two products, each rounded once.
        return out+additive_terms(('calc','add',(calc('modulate',(args[0],args[2])),calc('modulate',(args[1],invert(args[2])))),0),fits,depth+1)
    if fn=='multiplyAdd':
        return out+additive_terms(('calc','add',(calc('modulate',(args[0],args[1])),args[2]),0),fits,depth+1)
    if fn=='add':
        for a in additive_terms(args[0],fits,depth+1):
            for b in additive_terms(args[1],fits,depth+1):
                if len(a)+len(b)<MAX_PASSES:out.append(a+b)
    return out

def pass_plans(e,fits,fits_first,depth=0):
    """Pass lists [(expression, operation)] that leave e in the target. The
    first entry's operation is 'first' (written as authored)."""
    out=[[(e,'first')]] if fits_first(e) else []
    if e[0]!='calc' or depth>4:return out
    fn,args,scale=e[1:]
    def under(x):return pass_plans(x,fits,fits_first,depth+1)
    if scale:
        if fn=='modulate':
            # x2 in the product pass itself, any further x2 by doubling.
            for i in (0,1):
                if fits(args[1-i]):out+=[p+[(args[1-i],'multiply2')]+[(const([1]*3),'multiply2')]*(scale-1) for p in under(args[i])]
        if fn=='add':out+=under(('calc','add',(scaled(args[0],scale),scaled(args[1],scale)),0))
        out+=[p+[(const([1]*3),'multiply2')]*scale for p in under(('calc',fn,args,0))]
        return out
    if fn=='replace':return out+under(args[0])
    if fn=='interpolate':return out+under(('calc','add',(calc('modulate',(args[0],args[2])),calc('modulate',(args[1],invert(args[2])))),0))
    if fn=='multiplyAdd':return out+under(('calc','add',(calc('modulate',(args[0],args[1])),args[2]),0))
    if fn=='addMultiply':return out+under(('calc','modulate',(('calc','add',(args[0],args[1]),0),args[2]),0))
    if fn=='add':
        for i in (0,1):
            for p in under(args[i]):
                out+=[p+[(x,'add') for x in t] for t in additive_terms(args[1-i],fits)]
    if fn=='subtract':
        for p in under(args[0]):
            out+=[p+[(x,'subtract') for x in t] for t in additive_terms(args[1],fits)]
    if fn=='modulate':
        for i in (0,1):
            if fits(args[1-i]):out+=[p+[(args[1-i],'multiply')] for p in under(args[i])]
    return [p for p in out if len(p)<=MAX_PASSES]

def lower_pass(material,color,alpha,parameterized,allow_native_temporaries):
    """(stages, bindings, rgb, alp) of one pass, as compare_lanes schedules."""
    bindings,units=native_bindings(material,(color,alpha))
    try:rgb,alp=lane_program(color,units,False,allow_native_temporaries),lane_program(alpha,units,True,allow_native_temporaries)
    except Unsupported as first:
        try:
            alp=lane_program(alpha,units,True,allow_native_temporaries)
            rgb=lane_program(color,units,False,allow_native_temporaries,[item['spec'] for item in alp])
        except Unsupported:raise first
    return native_stages(rgb,alp),bindings,rgb,alp

def multipass(material,parameterized,allow_native_temporaries,before,error):
    """[(operation, stages, bindings, rgb, alp)] for the fewest passes that
    reproduce the material; compare ramps retried like compare_lanes."""
    compares=any(stage[lane][0]>=8 for stage in material['stages'] for lane in ('rgb_op','alpha_op'))
    try:
        for gain in (4,3,2) if compares else (4,):
            COMPARE_GAIN[0]=gain;APPROXIMATIONS[:]=before
            color,alpha=expressions(material,parameterized)
            memo={}
            def lowered(e,first):
                key=(id(e),first)
                if key not in memo:
                    try:result=lower_pass(material,e,alpha if first else const([1]),parameterized,allow_native_temporaries)
                    except Unsupported:result=None
                    memo[key]=(e,result) # Keeps e alive: its id stays unique.
                return memo[key][1]
            plans=pass_plans(color,lambda e:lowered(e,False) is not None,lambda e:lowered(e,True) is not None)
            if plans:
                plan=min(plans,key=len)
                return [(operation,*lowered(e,operation=='first')) for e,operation in plan]
    finally:COMPARE_GAIN[0]=4
    raise Unsupported(str(error)+'; no exact split into '+str(MAX_PASSES)+' passes')

def exact_fog(stages,bindings):
    """fog_mode.hpp fogRoute: a pass whose fog is exact per pixel or vertex. It
    needs a stage (one of the six, or the colour half of a sixth that only
    makes the alpha) and an input: texture unit 2 or the vertex alpha."""
    def reads(stage,lane):
        function=stage[lane+'_function'];used=1 if function=='replace' else 3 if function in ('interpolate','multiplyAdd','addMultiply') else 2
        return list(zip(stage[lane][:used],stage[lane+'_operand'][:used]))
    if len(stages)>5:
        last=stages[5]
        if reads(last,'rgb')!=[('previous','color')] or last['rgb_scale'] or \
           any(source=='constant' and operand not in ('alpha','oneMinusAlpha') for source,operand in reads(last,'alpha')):return False
    return len(bindings)<3 or not any(source=='primary' and operand in ('alpha','oneMinusAlpha')
                                      for stage in stages for lane in ('rgb','alpha') for source,operand in reads(stage,lane))

def one_draw(tries,compile_one,row):
    """The first of these (form of a material, crossed lanes) whose program has
    room for its fog: one as exact as the program in row, and a coarser one."""
    coarser=None
    for form,crossed in tries:
        try:found=compile_one(form,crossed)
        except Unsupported:continue
        if found[1]['passes'] or not exact_fog(found[0]['stages'],found[1]['bindings']):continue
        if set(found[1]['approximations'])<=set(row['approximations']):return found,coarser
        coarser=coarser or found
    return None,coarser

def fogged_again(record,row):
    """fog_mode.hpp fogOverlayExact: drawn a second time, only for its fog."""
    blend=[record['custom_blend'][k] for k in ('color','color_source','color_destination')]
    return blend==['add','one','zero'] and record['depth_test'] and record['depth_write'] and (record['depth'],record['alpha'])==('greaterEqual','always') and \
        not row['passes'] and not exact_fog(record['stages'],row['bindings'])

def fog_in_parts(data,source,compile_one,record,row):
    """What is still drawn twice mixes two images by the alpha of its vertices
    and shows a third, mostly the shadow of the clouds: no input is left for
    the fog. Most of its triangles have one alpha in all three vertices (255:
    the second image alone). They leave one, so they become a piece of their
    own (j3d_native_geometry.alone), drawn once. An opaque surface shows the
    same in any order."""
    for alpha,indices in sorted(vertex_alphas(data,source['source_material']).items(),key=lambda x:-x[1]):
        if alpha is None or indices<ALONE:continue
        form=dict(source,vertices=(None,None,None,alpha));found,_=one_draw([(form,False),(form,True)],compile_one,row)
        if not found:continue
        part,own=found;part['id']=source['id']|(len(row['passes'])+1)<<16
        row['passes'].append({'id':part['id'],'operation':'one vertex alpha','vertex_alpha':alpha,'bindings':own['bindings'],
                              'native_stage_count':len(part['stages']),'requires_fog':True,'record':part})

def fog_in_one_draw(data,source,compile_one,record,row):
    """A program of the material that has room for its fog, or the one it has.
    The GameCube fogs after its last stage. Here the fog takes a stage and an
    input, and a material without them is drawn twice, takes one factor for
    the whole draw or stays without fog (fog_mode.hpp fogRoute). Drawing a
    room twice costs more than its fog is worth (Diababa's: 23169 of its
    29403 indices)."""
    alphas,colours=vertex_alphas(data,source['source_material']),vertex_colours(data,source['source_material'])
    black={'black_konst0':True} if source['source_material'] in BLACK_KONST0.get(hashlib.sha256(data).hexdigest(),()) else {}
    # An alpha or a colour that is the same in every vertex is a constant. All
    # of them, each alone: with more constants a program may need more stages.
    alpha=next(iter(alphas)) if len(alphas)==1 else None;colour=next(iter(colours)) if len(colours)==1 else (None,)*3
    known=[v for v in dict.fromkeys(((None,None,None,alpha),(*colour,None),(*colour,alpha))) if v!=(None,)*4] or [(None,)*4]*bool(black)
    forms=[source]+[dict(source,vertices=v,**black) for v in known]
    exact,coarser=one_draw([(form,crossed) for crossed in (False,True) for form in forms][1:],compile_one,row) # The first is what it has.
    if exact:return exact
    # Or the vertices hold their alpha as their colour, where that is one for
    # all of them or read by nothing, and leave the alpha to the fog
    # (j3d_native_geometry.alpha_as_colour).
    if alphas and colours and alpha is None:
        form=dict(source,vertices=(*colour,None),alpha_as_colour=True,**black)
        exact,_=one_draw([(form,False),(form,True)],compile_one,row)
        if exact:return exact
    # A coarser compare only where the surface blends, so that nothing else
    # could fog it: for the MA09 waters the fog is what ends their pattern far
    # away, white on a picture they multiply (d_kankyo.cpp dKy_bg_MAxx_proc).
    blended=source['states']['blend'][0]!=0 or not record['depth_write']
    return coarser if coarser and len(record['stages'])==6 and blended else (record,row)

def fog_in_a_pair(source,pairs,compile_one,row):
    """The material with two of its images in one (native_image_pairs.py), in
    one draw that has room for its fog, or None. The ground and the moss of
    Diababa's room mix two images by a third at the same place: six stages and
    three images, and no fog at all."""
    def fogged(form):
        found,_=one_draw([(form,False),(form,True)],compile_one,row)
        if not found:raise Unsupported('No room for the fog')
        return found
    return pairs.one_pass(source,fogged) if pairs.allowed(source) else None

def direct_multipass(material,parameterized,allow_native_temporaries,before):
    """(mode, [(operation, stages, bindings, rgb, alp)]) of the direct route
    with the fewest passes, or None. Compare ramps stay exact."""
    states=material['states'];blend,depth=states['blend'],states['depth']
    if tuple(blend[:2])!=(1,4) or blend[2] not in (1,5):return None
    fogged=bool(states['fog'][0] or states['fog'][1])
    APPROXIMATIONS[:]=before
    color,alpha=expressions(material,parameterized);white,one=const([1]*3),const([1]);memo={}
    def lowered(c,a,fog=fogged):
        key=(id(c),id(a),fog)
        if key not in memo:
            result=None;limit=5 if fog else 6
            try:
                bindings,units=native_bindings(material,(c,a))
                try:lanes=tuple(lane_program(x,units,lane,allow_native_temporaries,limit=limit) for x,lane in ((c,False),(a,True)))
                except Unsupported:lanes=crossed_lanes(c,a,units,limit) if allow_native_temporaries else None
                if lanes:
                    stages=native_stages(*lanes)
                    if not fog or exact_fog(stages,bindings):result=(stages,bindings,*lanes)
            except Unsupported:pass
            memo[key]=(c,a,result) # Keeps both alive: their ids stay unique.
        return memo[key][2]
    def fewest(plans,operations):
        return min((plan for plan in plans if all(operation in operations for _,operation in plan)),key=len,default=None)
    # Later passes that read the target's alpha must not see an older one
    # where the draw failed its alpha test: the depth the first pass writes,
    # or an alpha of 0 written without the test, keeps those pixels out.
    code,reference=alpha_test(states['alpha']);writes=bool(depth[0] and depth[2])
    failing=[v for v in range(256) if not predicate(ALPHA_TESTS.index(code),v,reference)]
    found=[]
    for mode in ('repeat','target'):
        if mode=='target' and not writes and failing not in ([],[0]):continue
        later=alpha if mode=='repeat' else one
        plan=fewest(pass_plans(color,lambda e:lowered(e,later) is not None,lambda e:lowered(e,alpha) is not None),('first','add'))
        if plan and len(plan)>1:found.append((mode,[(operation,*lowered(e,alpha if operation=='first' else later)) for e,operation in plan]))
    fits_alpha=lambda e:lowered(white,e,False) is not None;fits_color=lambda e:lowered(e,one) is not None
    masks=fewest(pass_plans(alpha,fits_alpha,fits_alpha),('first','multiply'))
    plan=fewest(pass_plans(color,fits_color,fits_color),('first','add'))
    # The first mask alone writes the depth, by the authored alpha test.
    if masks and plan and (not failing or len(masks)==1 and (writes or failing==[0])):
        found.append(('alpha',[('alpha '+operation,*lowered(white,e,False)) for e,operation in masks]+[(operation,*lowered(e,one)) for e,operation in plan]))
    return min(found,key=lambda x:len(x[1]),default=None)

# Intermediate passes: colour and alpha split independently (the blend unit
# combines each lane with its own factors), at most 7 passes (indices 0-6;
# 7 is the composite). 'keep' leaves a lane alone (write mask off).
MAX_INTERMEDIATE_PASSES=7
ALPHA_BLEND={'first':('add','one','zero'),'add':('add','one','one'),'subtract':('reverseSubtract','one','one'),
             'multiply':('add','destinationAlpha','zero'),'multiply2':('add','destinationAlpha','sourceAlpha')}

# A composite that computes the outer part of the expression itself: the
# intermediate holds an inner value S (its passes, as above) and the
# composite's combiners evaluate the rest, O, reading S from unit0 (the
# intermediate colour at the fragment's own screen position, which takes the
# projected slot) and any other non-projected texture, constant or primary
# colour. Used only where no whole-expression chain exists (a signed sum
# over projected textures, two projected sums inside an interpolation). S is
# one calculation node of the lane (or the lane is computed by the
# composite alone); every candidate is checked by test_native_multipass.py
# against the GX TEV on bytes.
INTERMEDIATE_IMAGE=-1

def calc_nodes(e,out):
    if e[0]=='calc' and all(x is not e for x in out):
        out.append(e)
        for child in e[2]:calc_nodes(child,out)
    return out

def swapped(e,target,by):
    if e is target:return by
    if e[0]!='calc':return e
    args=tuple(swapped(child,target,by) for child in e[2])
    return e if all(a is b for a,b in zip(args,e[2])) else ('calc',e[1],args,e[3])

def chain_plan(color,alpha,lowered):
    """The fewest intermediate passes [(colour, colour op, alpha, alpha op)]
    that leave colour and alpha in the intermediate, or None."""
    white,one=const([1]*3),const([1])
    alpha_plans=pass_plans(alpha,lambda e:lowered(white,e) is not None,lambda e:lowered(white,e) is not None)
    best=None
    for alpha_plan in sorted(alpha_plans,key=len)[:8]:
        a0=alpha_plan[0][0]
        merged=pass_plans(color,lambda e:lowered(e,one) is not None,lambda e:lowered(e,a0) is not None)
        if merged:
            plan=min(merged,key=len)
            candidate=[(e,op,a0,'first') if k==0 else (e,op,None,'keep') for k,(e,op) in enumerate(plan)]+[(None,'keep',e,op) for e,op in alpha_plan[1:]]
        else:
            separate=pass_plans(color,lambda e:lowered(e,one) is not None,lambda e:lowered(e,one) is not None)
            if not separate:continue
            candidate=[(e,op,None,'keep') for e,op in min(separate,key=len)]+[(None,'keep',e,op) for e,op in alpha_plan]
        if best is None or len(candidate)<len(best):best=candidate
    return best if best and len(best)<=MAX_INTERMEDIATE_PASSES else None

def intermediate_multipass(material,parameterized,allow_native_temporaries,before,error):
    """([(colour op, alpha op, stages, bindings, rgb, alp)], composite) for
    the fewest intermediate passes: the colour plan and the alpha plan, the
    first alpha term folded into the first colour pass when both fit one
    pass. composite is None (the composite samples the intermediate as it
    is) or (stages, bindings, rgb, alp) of a composite that finishes the
    expression (see INTERMEDIATE_IMAGE)."""
    compares=any(stage[lane][0]>=8 for stage in material['stages'] for lane in ('rgb_op','alpha_op'))
    try:
        for gain in (4,3,2) if compares else (4,):
            COMPARE_GAIN[0]=gain;APPROXIMATIONS[:]=before
            color,alpha=expressions(material,parameterized)
            white,one=const([1]*3),const([1])
            memo={}
            def lowered(c,a):
                key=(id(c),id(a))
                if key not in memo:
                    try:result=lower_pass(material,c,a,parameterized,allow_native_temporaries)
                    except Unsupported:result=None
                    memo[key]=(c,a,result) # Keeps both alive: their ids stay unique.
                return memo[key][2]
            def passes_of(plan):
                return [(cop,aop,*lowered(c if c is not None else white,a if a is not None else one)) for c,cop,a,aop in plan]
            best=chain_plan(color,alpha,lowered)
            if best:return passes_of(best),None
            # Composite evaluation: the intermediate holds S, the composite O(S).
            coordinate=len(material['generators'])
            reading=dict(material,generators=list(material['generators'])+[(0,0,30,255)])
            source=('texture',INTERMEDIATE_IMAGE,coordinate)
            composite_memo={}
            def composite_lowered(c,a):
                key=(id(c),id(a))
                if key not in composite_memo:
                    try:result=lower_pass(reading,c,a,parameterized,allow_native_temporaries)
                    except Unsupported:result=None
                    composite_memo[key]=(c,a,result)
                return composite_memo[key][2]
            found=None
            for inner_color in calc_nodes(color,[])+[None]:
                outer_color=swapped(color,inner_color,('leaf',source,'color',False)) if inner_color is not None else color
                for inner_alpha in calc_nodes(alpha,[])+[None]:
                    if inner_color is None and inner_alpha is None:continue
                    outer_alpha=swapped(alpha,inner_alpha,('leaf',source,'alpha',False)) if inner_alpha is not None else alpha
                    if composite_lowered(outer_color,outer_alpha) is None:continue
                    plan=chain_plan(inner_color if inner_color is not None else white,inner_alpha if inner_alpha is not None else one,lowered)
                    if plan and (found is None or len(plan)<len(found[0])):found=(plan,outer_color,outer_alpha)
            if found:
                plan,outer_color,outer_alpha=found
                return passes_of(plan),composite_lowered(outer_color,outer_alpha)
    finally:COMPARE_GAIN[0]=4
    raise Unsupported(str(error)+'; no exact split into '+str(MAX_INTERMEDIATE_PASSES)+' intermediate passes')

def compile_material(material,*,allow_normalized_arithmetic=False,specialize_initial_constants=False,preserve_color_parameters=False,allow_native_temporaries=False,allow_multipass=False,crossed=False):
    APPROXIMATIONS.clear();passes=None;route='equal';composite_program=None
    if material.get('indirect_dropped'):approximate('Indirect texture warp dropped')
    if not allow_normalized_arithmetic:raise Unsupported('Source integer equivalence unproved; native normalized arithmetic must be selected explicitly')
    if specialize_initial_constants and preserve_color_parameters:raise Unsupported('Choose either snapshot specialization or native color parameters')
    if not specialize_initial_constants and not preserve_color_parameters:raise Unsupported('Initial constants are not proven immutable; snapshot specialization must be selected explicitly')
    if 'error' in material:raise Unsupported(material['error'])
    if material.get('cursor_constant'):
        # A zero interpolation factor selects the first live color. The
        # successor overwrites alpha independently of this sample.
        a,b=material['stages']
        need(a['rgb']==(2,4,8,15) and b['alpha']==(7,4,6,7),'Cursor equation changed')
        material=dict(material,stages=[dict(a,rgb=(2,15,15,15),alpha=(7,7,7,7)),b])
    if material.get('phase_atlas'):
        # The converter replaced the second image with the final animated
        # mask. The second transform now supplies the phase, not sample UVs.
        material=dict(material,stages=[dict(material['stages'][0],texture_slot=1,coordinate=1)])
    motion=material.get('motion_code',0)
    splash=material.get('splash_window',False)
    if splash:
        if not preserve_color_parameters:raise Unsupported('Water column requires animated color inputs')
        from native_splash import program
        stages,bindings=program(material)
        count=len(stages);rgb=alp=[]
    elif 0<motion<6 or motion==7:
        if not preserve_color_parameters:raise Unsupported('Water needs live colors and motion')
        from native_water import stage_program
        stages,bindings=stage_program(material)
        count=len(stages)
        rgb=alp=[]
    elif crossed:
        bindings,rgb,alp=crossed_pass(material,preserve_color_parameters,list(APPROXIMATIONS))
        stages=native_stages(rgb,alp);count=len(stages)
    else:
        before=list(APPROXIMATIONS);color,alpha=expressions(material,preserve_color_parameters)
        try:
            bindings,units=native_bindings(material,(color,alpha))
            rgb,alp=compare_lanes(material,color,alpha,units,preserve_color_parameters,allow_native_temporaries)
            stages=native_stages(rgb,alp)
        except Unsupported as error:
            if not allow_multipass or str(error) not in PASS_ERRORS:raise
            route=need_multipass(material,error)
            if route=='intermediate':
                direct=direct_multipass(material,preserve_color_parameters,allow_native_temporaries,before)
                if direct:route,passes=direct
            elif route=='equal':
                try:passes=multipass(material,preserve_color_parameters,allow_native_temporaries,before,error)
                except Unsupported:route='intermediate' # The alpha also needs splitting: the intermediate can.
            if route=='intermediate':
                passes,composite_program=intermediate_multipass(material,preserve_color_parameters,allow_native_temporaries,before,error)
                _,_,stages,bindings,rgb,alp=passes[0]
            else:_,stages,bindings,rgb,alp=passes[0]
        count=len(stages)
    if material.get('phase_atlas'):
        # The atlas has identical intensity and coverage. Sample the same
        # byte for both to keep the native view at 1 MiB without quantization.
        for stage in stages:
            for i,src in enumerate(stage['alpha']):
                if src=='texture0':
                    need(stage['alpha_operand'][i]=='alpha','Unexpected sun coverage selector')
                    stage['alpha_operand'][i]='red'
    if preserve_color_parameters:
        # Only live parameter vectors are read by the draw producer. A signed
        # initial register overwritten before its first use is irrelevant.
        vectors=material['registers'][:3]+material['konst']
        live={(b-1)//4 for s in stages for b in s.get('constant_bindings',[]) if b}
        if any(not 0<=c<=255 for i in live if i<7 for c in vectors[i]):
            raise Unsupported('Native color parameters require unsigned RGBA8 values')
    states=material['states'];blend=states['blend'];depth=states['depth'];cull=states['cull']
    if cull>2:raise Unsupported('Cull-all requires native draw visibility lowering')
    if blend[0] not in (0,1,3):raise Unsupported('Source logic blend requires native state lowering')
    factors=['zero','one','sourceColor','oneMinusSourceColor','sourceAlpha','oneMinusSourceAlpha','destinationAlpha','oneMinusDestinationAlpha']
    need(blend[1]<8 and blend[2]<8 and depth[0]<2 and depth[2]<2,'Source blend/depth flags')
    source,destination=(factors[blend[1]],factors[blend[2]]) if blend[0]==1 else ('one','one') if blend[0]==3 else ('one','zero')
    if blend[0]==1:
        if blend[1] in (2,3):source=['destinationColor','oneMinusDestinationColor'][blend[1]-2]
        # GX's overlapping CLR enum has distinct source/destination meanings.
    alpha_source={'destinationColor':'destinationAlpha','oneMinusDestinationColor':'oneMinusDestinationAlpha'}.get(source,source)
    alpha_destination={'sourceColor':'sourceAlpha','oneMinusSourceColor':'oneMinusSourceAlpha'}.get(destination,destination)
    compare=['never','less','equal','lessEqual','greater','notEqual','greaterEqual','always'];need(depth[1]<8,'Source depth comparison')
    reversed_depth={'less':'greater','lessEqual':'greaterEqual','greater':'less','greaterEqual':'lessEqual'}
    native_depth=reversed_depth.get(compare[depth[1]],compare[depth[1]])
    # GX updates the depth buffer only when the depth compare is enabled
    # (GXSetZMode: no update without compare; source_material.cpp does the
    # same). The PICA write mask works without the test, so a sky dome with
    # compare off / update on (vrbox_sora material 0) would write its finite
    # radius and hide every farther surface.
    depth_write=bool(depth[0] and depth[2])
    # Complementary alpha intervals on additive waves. Neither pass
    # writes depth and the intervals cannot overlap at any byte value.
    split_wave=(not passes and allow_multipass and not motion and
                tuple(states['alpha'][:5])==(3,50,1,6,240) and
                tuple(blend[:3])==(1,4,1) and not depth_write)
    if split_wave:
        native_alpha,reference='lessEqual',50
    elif splash:
        native_alpha,reference='greaterEqual',40
    elif motion==3:
        need(tuple(states['alpha'][:5])==(3,100,1,6,240),'Crest coverage predicate changed')
        native_alpha,reference='greaterEqual',240
    elif not motion and tuple(states['alpha'][:5])==(3,100,1,6,240) and bounded(alpha)[0]>F(101,255):
        # TakiKasan (Zora's Domain) adds 3/4 to a nonnegative product.
        # Only the upper interval can pass. Minimizing error over all
        # 256 values would select <=100 and discard every visible crest.
        native_alpha,reference='greaterEqual',240
    else:
        native_alpha,reference=alpha_test(states['alpha'])
    if states['early_depth'] and depth_write and native_alpha!='always':raise Unsupported('Observable pre-alpha depth writes require native pass lowering')
    images=[0]*3
    for n,binding in enumerate(bindings):images[n]=binding['image']+1
    equation='reverseSubtract' if blend[0]==3 else 'add'
    # The packed triangles preserve original clockwise winding. Citro3D
    # culls relative to CCW and the camera quarter-turn preserves orientation.
    record={'id':material['id'],'images':images,'stages':stages,'blend':'custom','custom_blend':{'color':equation,'alpha':equation,'color_source':source,'color_destination':destination,'alpha_source':alpha_source,'alpha_destination':alpha_destination},
        'cull':['none','back','front'][cull],'depth':native_depth,'depth_test':bool(depth[0]),'depth_write':depth_write,'alpha':native_alpha,'alpha_reference':reference,
        'requires_fog':bool(states['fog'][0] or states['fog'][1]),'initial_snapshot_only':not preserve_color_parameters}
    if splash:
        record['buffer_alpha_mask']=1
        record['buffer_rgb_mask']=2
    for lane,sequence in [('rgb',rgb),('alpha',alp)]:
        mask=sum(1<<n for n,item in enumerate(sequence) if item.get('buffer_update',False))
        if mask:record['buffer_'+lane+'_mask']=mask
    # A test that keeps two ranges, or one in the middle, and an alpha that wraps.
    ranges=[]
    # Ordon's stream (motion 3) lets its sum wrap too: with the sum stopped at 255
    # all of it shone at full strength, white under the light of the ending.
    if not passes and motion in (0,3) and not splash and not crossed and native_alpha!='always':
        from native_alpha_windows import draws
        low,high=(F(223,255),F(1)) if motion else bounded(alpha)
        ranges,note=draws(material,record,bindings,(int(low*255),-int(-high*255//1)),depth_write)
        if ranges and len(ranges)>1 and not allow_multipass:ranges=[]
    if motion==3 and allow_multipass:need(ranges,'Crest wrap not converted')
    if ranges:
        APPROXIMATIONS[:]=[a for a in APPROXIMATIONS if not a.startswith(('Alpha interval','Unclamped TEV'))]
        if note:approximate(note)
        split_wave=False;record=ranges[0];count=len(record['stages'])
    extra=[]
    for index,part in enumerate(ranges[1:],1):
        part['id']=material['id']|(index<<16)
        extra.append(dict(id=part['id'],operation='alpha range',bindings=bindings,native_stage_count=len(part['stages']),
                          requires_fog=record['requires_fog'],record=part))
    windows=[]
    if not ranges and not passes and allow_multipass and not motion and not splash and not depth_write and tuple(blend[:3])==(1,4,1) and tuple(states['alpha'][:5]) in ((3,50,1,6,240),(3,100,1,6,240)):
        from native_water import wave_windows
        windows=wave_windows(material,record,bindings)
    if windows:
        record=windows[0]
        count=len(record['stages'])
        for index,part in enumerate(windows[1:],1):
            part['id']=material['id']|(index<<16)
            extra.append(dict(id=part['id'],operation='wrapped alpha interval',bindings=bindings,
                              native_stage_count=len(part['stages']),requires_fog=record['requires_fog'],record=part))
        approximate('Wave coverage at byte precision near wrap boundaries')
    elif split_wave:
        upper=dict(record,id=material['id']|(1<<16),alpha='greaterEqual',alpha_reference=240)
        extra.append(dict(id=upper['id'],operation='upper alpha interval',bindings=bindings,
                          native_stage_count=count,requires_fog=record['requires_fog'],record=upper))
    # What the GX build's generated world levels look at (j3d_native_world_mips.py):
    # any indirect stage, the source alpha compare, the source blend, an opaque
    # depth-writing draw, and an alpha that shows in bands of its value.
    world_state={'indirect':bool(material.get('source_indirect')),'alpha_compare':list(states['alpha'][:5]),'blend':list(blend[:3]),
                 'opaque_depth':bool(depth[0] and depth[2] and blend[0]==0),'bands':bool(ranges or windows or split_wave)}
    if passes and route=='intermediate':
        authored={k:record[k] for k in ('custom_blend','cull','depth','depth_test','depth_write','alpha','alpha_reference','requires_fog','initial_snapshot_only')}
        replace={'color':'add','alpha':'add','color_source':'one','color_destination':'zero','alpha_source':'one','alpha_destination':'zero'}
        def lane_blend(color_op,alpha_op):
            color=('add','one','zero') if color_op=='first' else ('add','zero','one') if color_op=='keep' else PASS_BLEND[color_op]
            alpha=ALPHA_BLEND.get(alpha_op,('add','zero','one'))
            return {'color':color[0],'alpha':alpha[0],'color_source':color[1],'color_destination':color[2],'alpha_source':alpha[1],'alpha_destination':alpha[2]}
        record.update({'custom_blend':lane_blend(passes[0][0],passes[0][1]),'color_write':passes[0][0]!='keep','alpha_write':passes[0][1]!='keep',
                       'depth_write':False,'alpha':'always','alpha_reference':0,'requires_fog':False,'route':'intermediate_first'})
        for k,(color_op,alpha_op,pass_stages,pass_bindings,pass_rgb,pass_alp) in enumerate(passes[1:],1):
            operation=color_op if color_op!='keep' else 'alpha '+alpha_op
            pass_images=[0]*3
            for n,binding in enumerate(pass_bindings):pass_images[n]=binding['image']+1
            pass_record={'id':material['id']|k<<16,'images':pass_images,'stages':pass_stages,'blend':'custom',
                'custom_blend':lane_blend(color_op,alpha_op),'color_write':color_op!='keep','alpha_write':alpha_op!='keep',
                'cull':authored['cull'],'depth':authored['depth'],'depth_test':authored['depth_test'],'depth_write':False,'alpha':'always','alpha_reference':0,
                'requires_fog':False,'initial_snapshot_only':authored['initial_snapshot_only'],'route':'intermediate'}
            for lane,sequence in [('rgb',pass_rgb),('alpha',pass_alp)]:
                mask=sum(1<<n for n,item in enumerate(sequence) if item.get('buffer_update',False))
                if mask:pass_record['buffer_'+lane+'_mask']=mask
            extra.append({'id':pass_record['id'],'operation':operation,'bindings':pass_bindings,'native_stage_count':len(pass_stages),
                          'requires_fog':False,'record':pass_record})
        composite={'id':material['id']|COMPOSITE_PASS<<16,'images':[0,0,0],'blend':'custom',
            'stages':[{'rgb':['texture0','primary','primary'],'alpha':['texture0','primary','primary'],'rgb_operand':['color']*3,'alpha_operand':['alpha']*3,
                       'rgb_function':'replace','alpha_function':'replace','rgb_scale':0,'alpha_scale':0,'constant':0xffffffff}],
            **authored,'route':'composite'}
        composite_bindings=[]
        if composite_program:
            # The composite finishes the expression: unit0 is the
            # intermediate (no image), units 1-2 the material's own images.
            composite_stages,composite_bindings,composite_rgb,composite_alp=composite_program
            need(composite_bindings and composite_bindings[0]['image']==INTERMEDIATE_IMAGE and
                 not any(b['projective'] for b in composite_bindings[1:]),'Composite unit0 is the intermediate')
            composite['stages']=composite_stages
            for n,binding in enumerate(composite_bindings[1:],1):composite['images'][n]=binding['image']+1
            for lane,sequence in [('rgb',composite_rgb),('alpha',composite_alp)]:
                mask=sum(1<<n for n,item in enumerate(sequence) if item.get('buffer_update',False))
                if mask:composite['buffer_'+lane+'_mask']=mask
        extra.append({'id':composite['id'],'operation':'composite','bindings':composite_bindings,'native_stage_count':len(composite['stages']),'requires_fog':composite['requires_fog'],'record':composite})
    elif passes and route!='equal':
        # Direct route: the first pass is the authored draw (its depth,
        # alpha test and blend), the others add their colour by the same
        # alpha where it drew.
        writes=record['depth_write'];fogged=record['requires_fog'];target=record['custom_blend']['color_destination']
        keep={'alpha':'add','alpha_source':'zero','alpha_destination':'one'}
        test={k:record[k] for k in ('alpha','alpha_reference')} if route=='repeat' else {'alpha':'always','alpha_reference':0}
        if route!='repeat':
            record['custom_blend'].update(alpha='add',alpha_source='one',alpha_destination='zero')
            if not writes and record['alpha']!='always':record['alpha_test_depth_only']=True
        if route=='alpha':record.update(color_write=False,requires_fog=False)
        for k,(operation,pass_stages,pass_bindings,pass_rgb,pass_alp) in enumerate(passes[1:],1):
            pass_images=[0]*3
            for n,binding in enumerate(pass_bindings):pass_images[n]=binding['image']+1
            mask_pass=operation.startswith('alpha ');fog=fogged and not mask_pass
            pass_record={'id':material['id']|k<<16,'images':pass_images,'stages':pass_stages,'blend':'custom',
                'custom_blend':{'color':'add','color_source':'sourceAlpha' if route=='repeat' else 'destinationAlpha',
                                'color_destination':'oneMinusDestinationAlpha' if operation=='first' and target=='oneMinusSourceAlpha' else 'one',**keep},
                'cull':record['cull'],'depth':'equal' if writes else record['depth'],'depth_test':record['depth_test'],'depth_write':False,'color_write':not mask_pass,'alpha_write':mask_pass,**test,
                'requires_fog':fog,'initial_snapshot_only':record['initial_snapshot_only'],'later_pass':True}
            if mask_pass:pass_record['custom_blend'].update(alpha_source='destinationAlpha',alpha_destination='zero')
            if fog and operation=='add':pass_record['fog_black']=True
            for lane,sequence in [('rgb',pass_rgb),('alpha',pass_alp)]:
                mask=sum(1<<n for n,item in enumerate(sequence) if item.get('buffer_update',False))
                if mask:pass_record['buffer_'+lane+'_mask']=mask
            extra.append({'id':pass_record['id'],'operation':operation,'bindings':pass_bindings,'native_stage_count':len(pass_stages),
                          'requires_fog':fog,'record':pass_record})
    elif passes:
        # The first pass keeps the authored state; fog moves to the overlay
        # after the last pass, which therefore requires the per-draw fog.
        fogged=record['requires_fog'];record['requires_fog']=False
        for k,(operation,pass_stages,pass_bindings,pass_rgb,pass_alp) in enumerate(passes[1:],1):
            last=k==len(passes)-1;equation,color_source,color_destination=PASS_BLEND[operation]
            pass_images=[0]*3
            for n,binding in enumerate(pass_bindings):pass_images[n]=binding['image']+1
            pass_record={'id':material['id']|k<<16,'images':pass_images,'stages':pass_stages,'blend':'custom',
                'custom_blend':{'color':equation,'alpha':'add','color_source':color_source,'color_destination':color_destination,'alpha_source':'zero','alpha_destination':'one'},
                'cull':record['cull'],'depth':'equal','depth_test':True,'depth_write':False,'alpha_write':False,'alpha':'always','alpha_reference':0,
                'requires_fog':fogged and last,'initial_snapshot_only':record['initial_snapshot_only']}
            if fogged and last:pass_record['fog_after']=True
            for lane,sequence in [('rgb',pass_rgb),('alpha',pass_alp)]:
                mask=sum(1<<n for n,item in enumerate(sequence) if item.get('buffer_update',False))
                if mask:pass_record['buffer_'+lane+'_mask']=mask
            extra.append({'id':pass_record['id'],'operation':operation,'bindings':pass_bindings,'native_stage_count':len(pass_stages),
                          'requires_fog':pass_record['requires_fog'],'record':pass_record})
    return record,{'id':material['id'],'passes':extra,**({'route':route} if passes and route!='equal' else {}),'phase_atlas':material.get('phase_atlas',False),'motion_code':motion,**({'warp_scale7':True} if material.get('warp_scale7') else {}),**({'indirect_baked':True} if material.get('indirect_baked') else {}),**({'alpha_as_colour':True} if material.get('alpha_as_colour') else {}),'world_mip_state':world_state,'source_stage_count':len(material['stages']),'native_stage_count':count,'bindings':bindings,'requires_fog':record['requires_fog'],
        'fraction_policy':'nearest UNORM8 before scheduling','approximations':list(APPROXIMATIONS),
        'source_early_depth':states['early_depth'],'source_dither':states['dither'],'native_framebuffer_precision_validated':False,
        'blend_context':'RGBA-like native target, without source destination-alpha override; original framebuffer policy remains unconverted',
        'initial_snapshot_only':not preserve_color_parameters,'runtime_constant_updates_supported':preserve_color_parameters,
        'procedural_color_updates_supported':False,'specialized_source_constants':[] if preserve_color_parameters else ['tev_registers','konst_registers'],
        'native_color_parameter_mapping':({'registers':[0,1,2],'konst':[3,4,5,6],'signed_registers':{'low_byte':[8,9,10],'positive':[11,12,13],'negative':[14,15,16]},'domain':'unsigned RGBA8; signed registers as low byte and positive/negative parts; live material parameters on mapped models'} if preserve_color_parameters else None),
        'native_temporary_scheduling':allow_native_temporaries,'native_buffer_latency_gpu_validated':False,
        'arithmetic':'normalized native combiners','source_integer_equivalence':False,'lighting_texgen_sampler_animation_bindings_converted':False,'rendering_ready':False}

def convert(data,**options):
    """(material bank, receipt) of a model; for reading: a model is converted several times and gets the same."""
    from native_indirect import deriving
    return converted(bytes(data),deriving(),**options)

@lru_cache(maxsize=4)
def converted(data,deriving,*,allow_normalized_arithmetic=False,specialize_initial_constants=False,preserve_color_parameters=False,allow_native_temporaries=False,allow_multipass=False):
    from native_indirect import frame_copy_images
    from native_image_pairs import Pairs
    depths=frame_copy_images(data,{b'Zbuffer'});pairs=Pairs(data)
    records=[];rows=[]
    options=dict(allow_normalized_arithmetic=allow_normalized_arithmetic,specialize_initial_constants=specialize_initial_constants,preserve_color_parameters=preserve_color_parameters,allow_native_temporaries=allow_native_temporaries)
    for source in materials(data):
        try:
            record,row=compile_material(source,**options,allow_multipass=allow_multipass)
            if preserve_color_parameters and allow_native_temporaries and pairs.wanted(source,row):
                # Two images in one texture unit and the compare steps in the
                # alpha lane can spare its passes.
                record,row=pairs.one_pass(source,lambda m:compile_material(m,**options,crossed=True)) or (record,row)
            elif preserve_color_parameters and allow_native_temporaries and record['requires_fog'] and not row['passes'] and not exact_fog(record['stages'],row['bindings']):
                compile_one=lambda m,crossed:compile_material(m,**options,crossed=crossed)
                record,row=fog_in_one_draw(data,source,compile_one,record,row)
                if not exact_fog(record['stages'],row['bindings']):record,row=fog_in_a_pair(source,pairs,compile_one,row) or (record,row)
                if fogged_again(record,row):fog_in_parts(data,source,compile_one,record,row)
            if any(b['image'] in depths for b in row['bindings']):
                # ef_screen_sabaku. In Z16 -> IA8 the intensity is the
                # high depth byte. D24S8, viewed as ABGR bytes, has that
                # byte inverted in G. Test G == 0 by saturating 256*G.
                # On a match, stage 1 reads the middle depth byte (A).
                bindings=row['bindings']
                a,b,c=source['stages']
                need(len(bindings)==2 and bindings[1]['image'] in depths and
                     bindings[0]['image'] in frame_copy_images(data) and
                     [x['coordinate'] for x in bindings]==[0,2] and
                     a['alpha']==(6,4,6,7) and a['alpha_op'][0]==15 and a['konst_alpha_selector']==0 and
                     b['alpha']==(7,0,4,1) and b['alpha_op']==(0,0,2,1,0) and
                     a['texture_swap'][3]==0 and b['texture_swap'][3]==3 and
                     c['rgb']==(15,15,15,8) and c['alpha']==(7,7,7,0) and not row['passes'],
                     'Unknown depth copy formula')
                def depth_stage(fn,inputs,ops,scale):
                    return dict(rgb=['texture0','primary','primary'],rgb_function='replace',rgb_operand=['color']*3,
                        rgb_scale=0,alpha=inputs+['primary']*(3-len(inputs)),alpha_function=fn,
                        alpha_operand=ops+['alpha']*(3-len(ops)),alpha_scale=scale,constant=0xffffffff)
                gain=depth_stage('add',['previous','previous'],[],2)
                masked=depth_stage('modulate',['previous','texture1'],['oneMinusAlpha','oneMinusBlue'],0)
                final=depth_stage('subtract',['previous','constant'],[],2)
                final['constant_bindings']=[0,0,0,60] # negative part of register 0 alpha
                record['stages']=[depth_stage('replace',['texture1'],['green'],2),gain,dict(gain),masked,final]
                record.pop('buffer_alpha_mask',None)
                record.pop('buffer_rgb_mask',None)
                row.update(depth_snapshot=True,native_stage_count=5,
                    approximations=['Screen distortion sampled on the mesh'])
            records.append(record);records.extend(p['record'] for p in row['passes'])
            row['status']='native_parameter_template' if preserve_color_parameters else 'native_fragment_snapshot'
        except ValueError as error:row={'id':source['id'],'status':'refused','reason':str(error)}
        rows.append(row)
    packed=compile_materials(records) if records else None
    image_pairs,unread=pairs.receipt(rows)
    return packed,{'source_sha256':hashlib.sha256(data).hexdigest(),'records':records,'materials':rows,'image_pairs':image_pairs,'unread_images':unread,'rendering_ready':False,
        'scope':('Parameterized native fragment templates; unsigned color inputs require native scene/animation producers. ' if preserve_color_parameters else 'Initial native fragment snapshots only. ')+
            'Normalized arithmetic explicitly selected; original integer precision, vertex lighting, texgen, samplers, fog parameters and animation unresolved.'}
