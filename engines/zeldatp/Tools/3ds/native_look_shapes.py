#!/usr/bin/env python3
"""The combiner programs the game's code writes for its hand-made draws
(j2dnative::Look, dnativefx::Effect, the JPA particle looks, J2DPicture and
the fonts, and the TEV rewrites of J2DPictureEx/J2DTextBoxEx/J2DWindowEx),
transcribed from the C++ call by call. native_look_bank.py converts them
into the built-in look bank (Source/platforms/3ds/native/look_bank_builtin.inc).

The Look and Effect classes below set the same LookSource fields as
J2DNativeLook.h and d_native_fx.h. Each program() entry names the source
line it mirrors; when that code changes, change the entry. A program the
console meets and the bank lacks is refused and reported once in the log
("Native look missing: <key>"); native_look_bank_tool.py --import-missing
turns such lines into shapes for review."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from native_look_bank import clone,new_source

# GX enumerations (dolphin/gx/GXEnum.h).
CPREV,APREV,C0,A0,C1,A1,C2,A2,TEXC,TEXA,RASC,RASA,ONE,HALF,KONST,ZERO=range(16)
CA_APREV,CA_A0,CA_A1,CA_A2,CA_TEXA,CA_RASA,CA_KONST,CA_ZERO=range(8)
TEVPREV,TEVREG0,TEVREG1,TEVREG2=range(4)
COORD_NULL=MAP_NULL=COLOR_NULL=0xff
COLOR0,COLOR1,ALPHA0,ALPHA1,COLOR0A0,COLOR1A1,COLOR_ZERO=range(7)
TEV_ADD,TEV_SUB=0,1
CS_SCALE_1,CS_SCALE_2,CS_SCALE_4,CS_DIVIDE_2=range(4)
KCSEL_K0=0x0C;KASEL_K3_A=0x1F
MODULATE,DECAL,BLEND,REPLACE,PASSCLR=range(5)
RASTER=[0,1,0,1,0,1,7,5,6]

class Look:
    """j2dnative::Look (J2DNativeLook.h): GX-shaped setters over a LookSource."""
    effect=False
    def __init__(self):self.clear()
    def clear(self):
        self.src=new_source();self.src['swaps']=[[0,1,2,3] for _ in range(4)];self.src['swapValid']=15
    def stages(self,n):self.src['stageCount']=n
    def texgens(self,n):self.src['texgenCount']=n
    def noChannel(self):self.src['channelCount']=0
    def channel(self,vertexRgb=True,vertexAlpha=True,material=None):self.src['channelCount']=1
    def order(self,stage,coord,map_,chan):
        s=self.src['stages'][stage]
        s['textureEnabled']=map_<8;s['texture']=map_ if map_<8 else 0;s['coordinate']=coord if coord<8 else 0
        s['raster']=RASTER[chan] if chan<9 else 7
        if self.effect:s['rasterSwap']=0;s['textureSwap']=0
    def colorIn(self,stage,a,b,c,d):self.src['stages'][stage]['color']=[a,b,c,d]
    def alphaIn(self,stage,a,b,c,d):self.src['stages'][stage]['alpha']=[a,b,c,d]
    def colorOp(self,stage,op,bias,scale,clamp,out):self.src['stages'][stage]['colorOp']=[op,bias,scale,int(clamp),out]
    def alphaOp(self,stage,op,bias,scale,clamp,out):self.src['stages'][stage]['alphaOp']=[op,bias,scale,int(clamp),out]
    def add(self,stage,clamp=True):
        self.colorOp(stage,TEV_ADD,0,CS_SCALE_1,clamp,TEVPREV);self.alphaOp(stage,TEV_ADD,0,CS_SCALE_1,clamp,TEVPREV)
    def tevOp(self,stage,mode):
        c=RASC if stage==0 else CPREV;a=CA_RASA if stage==0 else CA_APREV
        if mode==MODULATE:self.colorIn(stage,ZERO,TEXC,c,ZERO);self.alphaIn(stage,CA_ZERO,CA_TEXA,a,CA_ZERO)
        elif mode==DECAL:self.colorIn(stage,c,TEXC,TEXA,ZERO);self.alphaIn(stage,CA_ZERO,CA_ZERO,CA_ZERO,a)
        elif mode==BLEND:self.colorIn(stage,c,ONE,TEXC,ZERO);self.alphaIn(stage,CA_ZERO,CA_TEXA,a,CA_ZERO)
        elif mode==REPLACE:self.colorIn(stage,ZERO,ZERO,ZERO,TEXC);self.alphaIn(stage,CA_ZERO,CA_ZERO,CA_ZERO,CA_TEXA)
        else:self.colorIn(stage,ZERO,ZERO,ZERO,c);self.alphaIn(stage,CA_ZERO,CA_ZERO,CA_ZERO,a)
        self.add(stage,True)
    def color(self,reg,value=(255,255,255,255)):
        self.src['colors'][reg]=list(value);self.src['colorValid']|=1<<reg
    def colorS10(self,reg,value=(255,255,255,255)):
        self.color(reg,value);self.src['maySigned']|=1<<reg
    def konst(self,i,value=(255,255,255,255)):self.src['konst'][i]=list(value);self.src['konstValid']|=1<<i
    def konstColorSel(self,stage,sel):self.src['stages'][stage]['konstColor']=sel
    def konstAlphaSel(self,stage,sel):self.src['stages'][stage]['konstAlpha']=sel
    def swapTable(self,t,r,g,b,a):self.src['swaps'][t]=[r,g,b,a];self.src['swapValid']|=1<<t
    def swapMode(self,stage,ras,tex):self.src['stages'][stage]['rasterSwap']=ras;self.src['stages'][stage]['textureSwap']=tex

class Effect(Look):
    """dnativefx::Effect (d_native_fx.h): as Look, order() also resets both swaps."""
    effect=True
    def add(self,stage,clamp):Look.add(self,stage,clamp)

def plain_stage(s,color,alpha,raster=7,op=(0,0,0,1,0),texture=None,coordinate=0):
    s['color']=list(color);s['alpha']=list(alpha);s['colorOp']=list(op);s['alphaOp']=list(op);s['raster']=raster
    if texture is not None:s['textureEnabled']=True;s['texture']=texture;s['coordinate']=coordinate

# ---- J2DNative.cpp's own programs and source_material.cpp's helpers --------
def pass_color():
    """source_material.cpp passColor(): fills (J2DNative fromFill)."""
    src=new_source();src['stageCount']=1;src['channelCount']=1;src['swaps']=[[0,1,2,3] for _ in range(4)];src['swapValid']=15
    plain_stage(src['stages'][0],(15,15,15,10),(7,7,7,5),raster=0)
    return src
def modulate_texture():
    src=pass_color();src['texgenCount']=1
    plain_stage(src['stages'][0],(15,8,10,15),(7,4,5,7),raster=0,texture=0)
    return src
def replace_texture():
    src=modulate_texture();src['stages'][0]['color']=[15,15,15,8];src['stages'][0]['alpha']=[7,7,7,4]
    return src

def text_font(ramp):
    """J2DNative.cpp setTextFont (JUTResFont::setGX)."""
    src=new_source();src['swaps']=[[0,1,2,3] for _ in range(4)];src['swapValid']=15;src['channelCount']=1;src['texgenCount']=1
    if not ramp:
        plain_stage(src['stages'][0],(15,8,10,15),(7,4,5,7),raster=0,texture=0);src['stageCount']=1
    else:
        src['colorValid']=6
        plain_stage(src['stages'][0],(2,4,8,15),(1,2,4,7),raster=7,texture=0)
        plain_stage(src['stages'][1],(15,0,10,15),(7,0,5,7),raster=0);src['stageCount']=2
    return src

def picture(count,transparent,ramp,color):
    """J2DNative.cpp fromPicture (J2DPicture::setTevMode)."""
    src=new_source();src['swaps']=[[0,1,2,3] for _ in range(4)];src['swapValid']=15;src['channelCount']=1;src['texgenCount']=count
    src['colorValid']|=8;src['konstValid']|=5
    i=0
    for i in range(count):
        s=src['stages'][i];t=transparent>>i&1
        if i==0:plain_stage(s,(8,15,15,15),(4 if t else 3,7,7,7),texture=0)
        else:
            plain_stage(s,(0,8,14,15),(0,4 if t else 3,6,7),texture=i,coordinate=i)
            s['konstColor']=0x20-i*4;s['konstAlpha']=0x22-i*4
    i=count
    if ramp:src['colorValid']|=6;plain_stage(src['stages'][i],(2,4,0,15),(1,2,0,7));i+=1
    if color:plain_stage(src['stages'][i],(15,0,10,15),(7,0,5,7),raster=0);i+=1
    src['stageCount']=i
    return src

# ---- J2DPictureEx / J2DTextBoxEx / J2DWindowEx TEV rewrites -----------------
# (setTevOrder/setTevStage/setStage tables; swaps and konst colours stay as
# the material had them: here the identity, native_blo_looks.py applies the
# same rewrites to every authored material.)
PICTURE_EX_COLOR=[(15,8,10,15),(15,8,10,15),(15,8,14,15),(15,8,14,0),(15,10,0,15),(2,4,8,15),(2,4,8,15),(2,4,0,15)]
PICTURE_EX_ALPHA=[(7,4,5,7),(5,7,7,7),(7,4,6,7),(7,4,6,0),(7,5,0,7),(1,2,4,7),(7,7,7,2),(1,2,0,7)]
PICTURE_EX_OP=[(0,0,0,1,0),(0,0,0,1,0),(0,0,0,0,0),(0,0,0,0,0),(0,0,0,1,0),(0,0,0,1,0),(0,0,0,1,0),(0,0,0,0,0)]
def set_stage(s,table_color,table_alpha,table_op,idx):
    s['color']=list(table_color[idx]);s['alpha']=list(table_alpha[idx]);s['colorOp']=list(table_op[idx]);s['alphaOp']=list(table_op[idx])
def set_order(s,value):
    info=value>>8;chan=value&0xff
    s['textureEnabled']=info<8;s['texture']=info if info<8 else 0;s['coordinate']=info if info<8 else 0
    s['raster']=RASTER[chan] if chan<9 else 7

def picture_ex(src,tex_gen,stage_num,ramp,opaque_intensity):
    """J2DPictureEx::setTevOrder + setTevStage + setTevKColorSel/KAlphaSel on `src`."""
    src=copy_source(src);src['stageCount']=stage_num;st=src['stages']
    if tex_gen==1:orders=[4] if not ramp else [0xff,0xff04]
    else:
        orders=[(i<<8)|0xff for i in range(tex_gen)]
        orders+=[0xff04] if not ramp else [0xffff,0xff04]
    for i in range(stage_num):set_order(st[i],orders[i])
    T=(PICTURE_EX_COLOR,PICTURE_EX_ALPHA,PICTURE_EX_OP)
    if tex_gen==1:
        if not ramp:set_stage(st[0],*T,1 if opaque_intensity else 0)
        else:set_stage(st[0],*T,6 if opaque_intensity else 5);set_stage(st[1],*T,4)
    else:
        set_stage(st[0],*T,2)
        for i in range(1,tex_gen):set_stage(st[i],*T,3)
        if not ramp:set_stage(st[tex_gen],*T,4)
        else:set_stage(st[tex_gen],*T,7);set_stage(st[tex_gen+1],*T,4)
    for i in range(tex_gen):
        st[i]['konstColor']=31-4*i if i<4 else 30-4*(i-4)
        st[i]['konstAlpha']=29-4*i if i<4 else 28-4*(i-4)
    src['konstValid']=15
    if ramp:src['colorValid']|=6
    if tex_gen>1:
        # Stages 1.. add TEXC x K unclamped; setTevKColor makes the K1 and K3
        # weights sum to at most 255, so the clamped native sum is exact.
        src['konstSums']=0b1010;src['approved']=('Unclamped TEV intermediate clamped',)
    return src

def picture_ex_variants(src):
    """Every shape J2DPictureEx's insert/remove/setBlackWhite can make of `src`."""
    for tex_gen in range(1,4):
        for ramp in (0,1):
            stage_num=(2 if ramp else 1) if tex_gen==1 else tex_gen+(2 if ramp else 1)
            for opaque in ((0,1) if tex_gen==1 else (0,)):
                yield f'texgen={tex_gen} ramp={ramp} opaque_intensity={opaque}',picture_ex(src,tex_gen,stage_num,ramp,opaque)
                if tex_gen==1 and ramp:
                    # insert() keeps one stage for one texture: the ramp without the vertex colour.
                    yield f'texgen=1 ramp=1 opaque_intensity={opaque} one stage',picture_ex(src,1,1,1,opaque)

TEXTBOX_COLOR=[(15,8,10,15),(2,4,8,15),(15,10,0,15)];TEXTBOX_ALPHA=[(7,4,5,7),(1,2,4,7),(7,5,0,7)];TEXTBOX_OP=[(0,0,0,1,0)]*3
def textbox_ex(src,ramp):
    """J2DTextBoxEx::setBlackWhite on `src`."""
    src=copy_source(src);src['stageCount']=2 if ramp else 1;st=src['stages']
    orders=[4,0xffff] if not ramp else [0xff,0xff04]
    for i in range(2):set_order(st[i],orders[i])
    T=(TEXTBOX_COLOR,TEXTBOX_ALPHA,TEXTBOX_OP)
    if not ramp:set_stage(st[0],*T,0)
    else:set_stage(st[0],*T,1);set_stage(st[1],*T,2);src['colorValid']|=6
    return src

WINDOW_COLOR=[(15,8,10,15),(15,8,10,15),(15,10,0,15),(2,4,8,15),(2,4,8,15),(15,15,15,10)]
WINDOW_ALPHA=[(7,4,5,7),(5,7,7,7),(7,5,0,7),(1,2,4,7),(7,7,7,2),(7,7,7,5)];WINDOW_OP=[(0,0,0,1,0)]*6
def window_ex(src,ramp,opaque_intensity):
    """J2DWindowEx::setBlackWhite on one frame material `src`."""
    src=copy_source(src);src['stageCount']=2 if ramp else 1;st=src['stages']
    orders=[4,0xffff] if not ramp else [0xff,0xff04]
    for i in range(2):set_order(st[i],orders[i])
    T=(WINDOW_COLOR,WINDOW_ALPHA,WINDOW_OP)
    if not ramp:set_stage(st[0],*T,1 if opaque_intensity else 0)
    else:set_stage(st[0],*T,4 if opaque_intensity else 3);set_stage(st[1],*T,2);src['colorValid']|=6
    return src

def copy_source(src):
    return clone(src)

def identity_material():
    """A cleared J2D material as J2DMaterialFactory leaves one: all registers,
    konst colours and swap tables set."""
    src=new_source();src['swaps']=[[0,1,2,3] for _ in range(4)];src['swapValid']=15;src['colorValid']=15;src['konstValid']=15
    src['channelCount']=1;src['texgenCount']=1;src['maySigned']=0xe
    return src

# ---- JPA particles (JPANative.cpp look) ------------------------------------
ST_CA=[(ZERO,TEXC,ONE,ZERO),(ZERO,C0,TEXC,ZERO),(C0,ONE,TEXC,ZERO),(C1,C0,TEXC,ZERO),(ZERO,TEXC,C0,C1),(ZERO,ZERO,ZERO,C0)]
ST_AA=[(CA_ZERO,CA_TEXA,CA_A0,CA_ZERO),(CA_ZERO,CA_ZERO,CA_ZERO,CA_A0)]
def jpa_look(color_sel,alpha_sel,child,second):
    """The particle's own colour is the vertices': register 0 of the disc's look."""
    src=new_source();src['swaps']=[[0,1,2,3] for _ in range(4)];src['swapValid']=15
    src['channelCount']=1;src['texgenCount']=2 if second else 1
    s0=src['stages'][0];s0['textureEnabled']=True;s0['texture']=1 if child else 0;s0['coordinate']=0;s0['raster']=0
    s0['color']=[RASC if x==C0 else RASA if x==A0 else x for x in ST_CA[color_sel]];s0['alpha']=[CA_RASA if x==CA_A0 else x for x in ST_AA[alpha_sel]]
    s0['colorOp']=[0,0,0,1,0];s0['alphaOp']=[0,0,0,1,0]
    src['colorValid']=6;src['stageCount']=1
    if second:
        s1=src['stages'][1];s1['textureEnabled']=True;s1['texture']=3;s1['coordinate']=1;s1['raster']=7
        s1['color']=[ZERO,TEXC,CPREV,ZERO];s1['alpha']=[CA_ZERO,CA_TEXA,CA_APREV,CA_ZERO];s1['colorOp']=[0,0,0,1,0];s1['alphaOp']=[0,0,0,1,0]
        src['stageCount']=2
    return src

# ---- the hand-made draws --------------------------------------------------------
def window_look(transparent,ramp):
    """J2DWindow.cpp windowLook."""
    l=Look();l.channel(True,True);l.texgens(1)
    if not ramp:
        l.order(0,0,0,COLOR0A0);l.colorIn(0,ZERO,TEXC,RASC,ZERO)
        if transparent:l.alphaIn(0,CA_ZERO,CA_TEXA,CA_RASA,CA_ZERO)
        else:l.color(TEVREG2);l.alphaIn(0,CA_ZERO,CA_A2,CA_RASA,CA_ZERO)
        l.add(0);l.stages(1)
    else:
        l.order(0,0,0,COLOR_NULL);l.color(TEVREG0);l.color(TEVREG1);l.colorIn(0,C0,C1,TEXC,ZERO)
        if transparent:l.alphaIn(0,CA_A0,CA_A1,CA_TEXA,CA_ZERO)
        else:l.color(TEVREG2);l.alphaIn(0,CA_A0,CA_A1,CA_A2,CA_ZERO)
        l.add(0);l.order(1,COORD_NULL,MAP_NULL,COLOR0A0);l.colorIn(1,ZERO,CPREV,RASC,ZERO);l.alphaIn(1,CA_ZERO,CA_APREV,CA_RASA,CA_ZERO)
        l.add(1);l.stages(2)
    return l.src

def pass_clear(channel_order=COLOR0A0):
    """GX_PASSCLR of channel 0 (J2DWindow::drawContents, d_drawlist 283/326, d_a_bg_obj)."""
    l=Look();l.channel(True,True);l.stages(1);l.order(0,COORD_NULL,MAP_NULL,channel_order);l.tevOp(0,PASSCLR);return l.src

def native_debug(lit):
    """m_Do_ext.cpp nativeDebug::look."""
    l=Look();l.channel(lit,lit);l.stages(1);l.order(0,COORD_NULL,MAP_NULL,COLOR0A0);l.color(TEVREG0)
    if lit:l.colorIn(0,ZERO,RASC,C0,ZERO)
    else:l.colorIn(0,ZERO,ZERO,ZERO,C0)
    l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0);l.add(0);return l.src

def cloth():
    """m_Do_ext.cpp mDoExt_nativeClothDraw."""
    l=Look();l.stages(1);l.texgens(1);l.channel(True,True);l.order(0,0,0,COLOR0A0)
    l.color(TEVREG1);l.color(TEVREG2);l.konst(1);l.konst(2);l.konst(3);l.color(TEVREG0);l.konst(0)
    l.konstColorSel(0,KCSEL_K0);l.konstAlphaSel(0,KASEL_K3_A)
    l.colorIn(0,KONST,TEXC,RASC,C0);l.colorOp(0,TEV_ADD,0,CS_SCALE_4,True,TEVPREV)
    l.alphaIn(0,CA_ZERO,CA_KONST,CA_TEXA,CA_ZERO);l.alphaOp(0,TEV_ADD,0,CS_SCALE_1,True,TEVPREV)
    return l.src

def drawlist():
    out=[]
    l=Look();l.channel(False,False);l.texgens(1);l.stages(1);l.order(0,0,0,COLOR0A0);l.tevOp(0,MODULATE)
    out.append(('d_drawlist.cpp:432 modulate',l.src))
    for alpha_reg in (0,1):
        l=Look();l.noChannel();l.color(TEVREG0);l.color(TEVREG1);l.texgens(1);l.stages(1);l.order(0,0,0,COLOR_NULL)
        l.colorIn(0,C1,C0,TEXC,ZERO)
        if alpha_reg:l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0)
        else:l.alphaIn(0,CA_A1,CA_A0,CA_TEXA,CA_ZERO)
        l.add(0);out.append((f'd_drawlist.cpp:512 field_0x46={alpha_reg}',l.src))
    l=Look();l.noChannel();l.color(TEVREG0);l.color(TEVREG1);l.texgens(2);l.stages(2)
    l.order(0,0,0,COLOR_NULL);l.colorIn(0,C1,C0,TEXC,ZERO);l.alphaIn(0,CA_A1,CA_A0,CA_TEXA,CA_ZERO);l.add(0)
    l.order(1,1,1,COLOR_NULL);l.colorIn(1,ZERO,TEXC,CPREV,ZERO);l.alphaIn(1,CA_ZERO,CA_TEXA,CA_APREV,CA_ZERO);l.add(1)
    out.append(('d_drawlist.cpp:914/1018 two maps',l.src))
    for count in (1,2,3):
        l=Look();l.noChannel()
        for n in range(count):
            l.color(TEVREG0+n);l.order(n,n,n,COLOR_NULL)
            l.colorIn(n,ZERO,C0+n*2,TEXC,CPREV if n else ZERO);l.alphaIn(n,CA_ZERO,CA_A0+n,CA_TEXA,CA_APREV if n else CA_ZERO);l.add(n)
        l.stages(count);out.append((f'd_drawlist.cpp:1114 maps={count}',l.src))
    l=Look();l.channel(False,False);l.color(TEVREG0);l.stages(1);l.order(0,COORD_NULL,MAP_NULL,COLOR0A0)
    l.colorIn(0,ZERO,ZERO,ZERO,C0);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0);l.add(0)
    out.append(('d_drawlist.cpp:1300 line colour',l.src))
    out.append(('d_drawlist.cpp:283/326 material colour',pass_clear()))
    return out

def screens():
    out=[]
    l=Effect();l.noChannel();l.texgens(1);l.stages(1);l.order(0,0,0,COLOR_NULL)
    l.colorIn(0,ZERO,ZERO,ZERO,TEXC);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_TEXA);l.add(0,True)
    out.append(('m_Do_graphic.cpp:2208 snapshot',l.src))
    l=Look();l.noChannel();l.texgens(1);l.stages(1);l.order(0,0,0,COLOR_NULL)
    l.colorIn(0,ZERO,ZERO,ZERO,TEXC);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_ZERO);l.add(0)
    out.append(('d_gameover.cpp:53 capture',l.src))
    l=Look();l.noChannel();l.texgens(1);l.color(TEVREG0);l.stages(1);l.order(0,0,0,COLOR_NULL)
    l.colorIn(0,ZERO,ZERO,ZERO,TEXC);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0);l.add(0)
    out.append(('d_menu_window.cpp:99 capture',l.src))
    l=Look();l.noChannel();l.texgens(1);l.stages(1);l.order(0,0,0,COLOR_NULL);l.color(TEVREG0);l.color(TEVREG1)
    l.colorIn(0,C1,C0,TEXC,ZERO);l.alphaIn(0,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);l.add(0)
    out.append(('d_a_player.cpp:554',l.src))
    l=Look();l.stages(1);l.channel(True,True);l.order(0,COORD_NULL,MAP_NULL,COLOR0A0);l.tevOp(0,PASSCLR)
    out.append(('d_a_bg_obj.cpp:43',l.src))
    l=Effect();l.noChannel();l.color(TEVREG0);l.texgens(1);l.stages(1);l.order(0,0,0,COLOR_NULL)
    l.colorIn(0,ZERO,ZERO,ZERO,C0);l.alphaIn(0,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);l.add(0,True)
    out.append(('d_a_alink_effect.inc:2043 blur',l.src))
    l=Look();l.stages(1);l.texgens(0);l.channel(False,False);l.order(0,COORD_NULL,MAP_NULL,COLOR0A0);l.color(TEVREG0)
    l.colorIn(0,ZERO,ZERO,ZERO,C0);l.colorOp(0,TEV_ADD,0,CS_SCALE_1,True,TEVPREV)
    l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0);l.alphaOp(0,TEV_ADD,0,CS_SCALE_1,True,TEVPREV)
    out.append(('d_a_mirror.cpp:127 black',l.src))
    l.texgens(1);l.order(0,0,0,COLOR_NULL);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_TEXA)
    l.alphaOp(0,TEV_ADD,0,CS_SCALE_1,True,TEVPREV);l.noChannel()
    out.append(('d_a_mirror.cpp:186 image',l.src))
    l=Look();l.channel(False,False);l.stages(1);l.order(0,COORD_NULL,MAP_NULL,COLOR0A0)
    l.colorIn(0,ZERO,ZERO,ZERO,ZERO);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_ZERO);l.add(0)
    out.append(('d_ovlp_fade_native.h:43 black',l.src))
    l=Look();l.channel(False,False);l.texgens(1);l.stages(1);l.order(0,0,0,COLOR0A0)
    l.colorIn(0,ZERO,RASC,TEXC,ZERO);l.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_ZERO);l.add(0)
    out.append(('d_ovlp_fade_native.h:75 capture',l.src))
    return out

def kankyo():
    """d_kankyo_rain.cpp effects (dnativefx::Effect)."""
    out=[]
    # 2527: lens flare rings; the second pass (i == 1) rewrites stage 0 to one stage.
    fx=Effect();fx.noChannel();fx.texgens(3);fx.stages(3)
    fx.order(0,0,0,COLOR_NULL);fx.colorIn(0,TEXC,ZERO,ZERO,C0);fx.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_ZERO);fx.add(0,True)
    fx.order(1,1,1,COLOR_NULL);fx.colorIn(1,CPREV,ZERO,ZERO,ZERO);fx.alphaIn(1,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);fx.add(1,False)
    fx.order(2,2,2,COLOR_NULL);fx.colorIn(2,CPREV,ZERO,ZERO,ZERO);fx.alphaIn(2,CA_ZERO,CA_TEXA,CA_APREV,CA_ZERO);fx.add(2,False)
    fx.color(TEVREG0);fx.color(TEVREG1)
    out.append(('d_kankyo_rain.cpp:2527 sun rings',copy_source(fx.src)))
    fx.stages(1);fx.colorIn(0,C1,C0,TEXC,ZERO);fx.alphaIn(0,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);fx.add(0,True)
    out.append(('d_kankyo_rain.cpp:2554 sun ball',copy_source(fx.src)))
    # 3456: flare rays; 3625: flare discs (the same Effect).
    fx=Effect();fx.texgens(0);fx.stages(1);fx.noChannel();fx.color(TEVREG0);fx.order(0,COORD_NULL,MAP_NULL,COLOR_NULL)
    fx.colorIn(0,ZERO,ZERO,ZERO,C0);fx.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_A0);fx.add(0,True)
    out.append(('d_kankyo_rain.cpp:3456 flare rays',copy_source(fx.src)))
    fx.noChannel();fx.texgens(1);fx.stages(1);fx.order(0,0,0,COLOR_NULL);fx.colorIn(0,C1,C0,TEXC,ZERO)
    fx.alphaIn(0,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);fx.add(0,True);fx.color(TEVREG0);fx.color(TEVREG1)
    out.append(('d_kankyo_rain.cpp:3625 flare discs',copy_source(fx.src)))
    # 3897 rain; 4349 housi; 4761, 5800, 7600, 8220 (alpha TEXA*RASA order), 7851.
    fx=Effect();fx.channel(True,True);fx.texgens(1);fx.stages(1);fx.order(0,0,0,COLOR0A0)
    fx.colorIn(0,ZERO,RASC,TEXC,ZERO);fx.alphaIn(0,CA_ZERO,CA_RASA,CA_TEXA,CA_ZERO);fx.add(0,True)
    out.append(('d_kankyo_rain.cpp:3897 rain',fx.src))
    fx=Effect();fx.noChannel();fx.color(TEVREG0);fx.color(TEVREG1);fx.texgens(1);fx.stages(1);fx.order(0,0,0,COLOR_NULL)
    fx.colorIn(0,C1,C0,TEXC,ZERO);fx.alphaIn(0,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);fx.add(0,True)
    out.append(('d_kankyo_rain.cpp:4125 sibuki',fx.src))
    for line,alpha in (('4349/4761/5800/7600',(CA_ZERO,CA_RASA,CA_TEXA,CA_ZERO)),('7869/8220',(CA_ZERO,CA_TEXA,CA_RASA,CA_ZERO))):
        fx=Effect();fx.channel(True,True);fx.color(TEVREG1);fx.texgens(1);fx.stages(1);fx.order(0,0,0,COLOR0A0)
        fx.colorIn(0,C1,RASC,TEXC,ZERO);fx.alphaIn(0,*alpha);fx.add(0,True)
        out.append((f'd_kankyo_rain.cpp:{line} C1 lerp',fx.src))
    fx=Effect();fx.channel(True,True);fx.texgens(0);fx.stages(1);fx.order(0,COORD_NULL,MAP_NULL,COLOR0A0)
    fx.colorIn(0,ZERO,ZERO,ZERO,RASC);fx.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_RASA);fx.add(0,True)
    out.append(('d_kankyo_rain.cpp:5392 stars',fx.src))
    fx=Effect();fx.channel(False,False);fx.texgens(2);fx.stages(2)
    fx.order(0,0,0,COLOR0A0);fx.colorIn(0,ZERO,TEXC,C0,C1);fx.alphaIn(0,CA_TEXA,CA_ZERO,CA_ZERO,CA_ZERO);fx.add(0,True)
    fx.order(1,1,1,COLOR0A0);fx.colorIn(1,CPREV,ZERO,ZERO,ZERO);fx.alphaIn(1,CA_ZERO,CA_A0,CA_TEXA,CA_ZERO);fx.add(1,False)
    fx.color(TEVREG1);fx.color(TEVREG0)
    out.append(('d_kankyo_rain.cpp:5883 clouds',fx.src))
    fx=Effect();fx.channel(True,True);fx.color(TEVREG1);fx.texgens(2);fx.stages(2)
    fx.order(0,0,0,COLOR0A0);fx.colorIn(0,ZERO,TEXC,RASC,C1);fx.alphaIn(0,CA_TEXA,CA_ZERO,CA_ZERO,CA_ZERO);fx.add(0,True)
    fx.order(1,1,1,COLOR0A0);fx.colorIn(1,CPREV,ZERO,ZERO,ZERO);fx.alphaIn(1,CA_ZERO,CA_RASA,CA_TEXA,CA_ZERO);fx.add(1,False)
    out.append(('d_kankyo_rain.cpp:7121 senses',fx.src))
    fx=Effect();fx.channel(True,True);fx.texgens(1);fx.order(0,0,0,COLOR0A0)
    fx.konst(0);fx.konstColorSel(0,KCSEL_K0);fx.stages(2)
    fx.colorIn(0,KONST,ONE,TEXC,ZERO);fx.alphaIn(0,CA_ZERO,CA_ZERO,CA_ZERO,CA_TEXA);fx.add(0,True)
    fx.order(1,COORD_NULL,MAP_NULL,COLOR0A0);fx.colorIn(1,ZERO,CPREV,RASC,ZERO);fx.alphaIn(1,CA_ZERO,CA_APREV,CA_RASA,CA_ZERO);fx.add(1,True)
    out.append(('d_kankyo_rain.cpp:7856 evil batch 2',fx.src))
    return out

def programs():
    """(name, LookSource) of every code-written program."""
    yield 'J2DNative fill (passColor)',pass_color()
    yield 'source_material modulateTexture',modulate_texture()
    yield 'source_material replaceTexture',replace_texture()
    for ramp in (0,1):yield f'J2DNative text font ramp={ramp}',text_font(ramp)
    for count in range(1,4):
        for transparent in range(1<<count):
            for ramp in (0,1):
                for color in (0,1):yield f'J2DNative picture count={count} transparent={transparent} ramp={ramp} color={color}',picture(count,transparent,ramp,color)
    base=identity_material()
    for name,src in picture_ex_variants(base):yield 'J2DPictureEx '+name,src
    for ramp in (0,1):yield f'J2DTextBoxEx ramp={ramp}',textbox_ex(base,ramp)
    for ramp in (0,1):
        for opaque in (0,1):yield f'J2DWindowEx ramp={ramp} opaque_intensity={opaque}',window_ex(base,ramp,opaque)
    for transparent in (0,1):
        for ramp in (0,1):yield f'J2DWindow.cpp windowLook transparent={transparent} ramp={ramp}',window_look(transparent,ramp)
    yield 'J2DWindow.cpp drawContents',pass_clear()
    for lit in (0,1):yield f'm_Do_ext.cpp nativeDebug lit={lit}',native_debug(lit)
    yield 'm_Do_ext.cpp cloth',cloth()
    yield from drawlist()
    yield from screens()
    yield from kankyo()
    for color_sel in range(6):
        for alpha_sel in (0,1):
            for child in (0,1):
                for second in (0,1):yield f'JPANative look color={color_sel} alpha={alpha_sel} child={child} second={second}',jpa_look(color_sel,alpha_sel,child,second)

# ---- the built-in bank ----------------------------------------------------------
from pathlib import Path
import argparse,sys
OUTPUT=Path(__file__).resolve().parents[2]/'Source/platforms/3ds/native/look_bank_builtin.inc'
TRIALS=40

def builtin_bank(trials=TRIALS):
    """(bank bytes, rows): every code-written program converted, or SystemExit
    naming the ones that are not."""
    from native_look_bank import build,encode
    entries,rows=build(programs(),trials)
    bad=[r for r in rows if r['status'] not in ('converted','shared')]
    if bad:
        for r in bad:print(f"{r['name']}: {r['status']} {r.get('reason','')}",file=sys.stderr)
        raise SystemExit(f'{len(bad)} code-written looks do not convert')
    return encode(entries),rows

def builtin_keys():
    """The keys of builtin_bank(), without converting its programs again."""
    from native_look_bank import key_bytes,variants
    return {key_bytes(src,signed) for _,src in programs() for signed in variants(src)}

def inc_text(data):
    from native_look_bank import cpp_bytes
    return ('// Generated by Tools/3ds/native_look_shapes.py --write: the built-in look\n'
            '// bank (LOOK_BANK_FORMAT.md) of the programs the game code writes.\n'+cpp_bytes(data,'builtinBank')+'\n')

def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--write',action='store_true',help='regenerate look_bank_builtin.inc')
    mode.add_argument('--check',action='store_true',help='fail when look_bank_builtin.inc differs')
    mode.add_argument('--report',action='store_true',help='list every program and its conversion')
    args=parser.parse_args()
    data,rows=builtin_bank()
    text=inc_text(data)
    if args.report:
        for r in rows:print(r)
    converted=[r for r in rows if r['status']=='converted']
    worst=max(max(r['worst_exact'],r['worst_rounded']) for r in converted)
    summary=f'{len(rows)} programs, {len(converted)} looks, {len(data)} bytes, worst {worst:g} bytes'
    if args.write:
        OUTPUT.write_text(text);print('wrote',OUTPUT,summary)
    elif args.check:
        if not OUTPUT.exists() or OUTPUT.read_text()!=text:raise SystemExit(f'{OUTPUT} is stale: run native_look_shapes.py --write')
        print('look bank up to date:',summary)

if __name__=='__main__':main()
