"""Mac native model-plan writer; no original hierarchy/source enums in output."""
from native_mesh_pack import MAX_MODEL_PARTS
import struct,zlib
from native_material_pack import integer,enum
WRAPS=['clamp','repeat','mirror'];FILTERS=['nearest','linear'];LEVELS=[*FILTERS,'blended'] # contracts.hpp Filter
REQUIREMENTS={'poses':1,'texgen':2,'lighting':4,'fog':8,'ordering':16,'colors':32}
MAX_FILE=48+MAX_MODEL_PARTS*(64+48)

def sampler_bytes(s):
    fields={'wrap_s','wrap_t','magnify','minify','mipmap','first_level','last_level','lod_bias'}
    if not isinstance(s,dict) or set(s)-fields:raise ValueError('Native sampler fields')
    a=bytearray(12)
    for n,field in enumerate(['wrap_s','wrap_t','magnify','minify','mipmap']):a[n]=enum(s.get(field,'clamp' if n<2 else 'linear' if n<4 else 'nearest'),WRAPS if n<2 else FILTERS if n<4 else LEVELS)
    a[5]=integer(s.get('first_level',0),7);a[6]=integer(s.get('last_level',0),7)
    bias=s.get('lod_bias',0)
    if type(bias) is not int or not -4096<=bias<=4095 or a[5]>a[6]:raise ValueError('Native sampler interval/bias')
    struct.pack_into('<h',a,8,bias);return bytes(a)

def compile_plan(plan):
    if not isinstance(plan,dict) or set(plan)!={'schema','parts','uniforms','requirements'} or plan['schema'] not in tuple('dusklight-native-model-plan/%d'%n for n in range(1,5)):raise ValueError('Native model-plan schema')
    parts,uniforms,requirements=plan['parts'],plan['uniforms'],plan['requirements']
    if not isinstance(parts,list) or not 1<=len(parts)<=MAX_MODEL_PARTS or not isinstance(uniforms,list) or not 1<=len(uniforms)<=MAX_MODEL_PARTS:raise ValueError('Native model-plan counts')
    if not isinstance(requirements,list) or len(set(requirements))!=len(requirements) or any(r not in REQUIREMENTS for r in requirements):raise ValueError('Native model-plan input requirements')
    version=int(plan['schema'][-1])
    fields={'material','anchor','palette'}
    # Version 3 = version 2 whose uniform material IDs may carry a multipass
    # pass index in bits 16-18 (material | pass<<16). Version 4 = version 3
    # with up to sixteen 16-bit matrix IDs a slot where eight 32-bit ones were.
    mapped=version>=2
    if mapped:fields.update(['coordinates','color_mask'])
    allowed=fields|({'vertex_color','phase_atlas','scene_inputs','motion_code','signed_mask','warp_scale7','indirect_baked','scene_snapshot','depth_snapshot'} if mapped else set())
    if any(not isinstance(u,dict) or not fields<=set(u)<=allowed for u in uniforms):raise ValueError('Native uniform slot fields')
    prefix=bytearray();slots=bytearray();used=set()
    for index,p in enumerate(parts):
        if not isinstance(p,dict) or set(p)!={'mesh','material','uniform_slot','sampler_mask','samplers','pass'}:raise ValueError('Native part fields')
        mesh,material=integer(p['mesh'],0xffffffff),integer(p['material'],0xffffffff);slot=integer(p['uniform_slot'],len(uniforms)-1);mask=integer(p['sampler_mask'],7)
        if not mesh or not material or material!=uniforms[slot]['material']:raise ValueError('Native part material/slot binding')
        if mapped:
            coords=uniforms[slot]['coordinates']
            # The composite of an intermediate chain (pass index 7) samples
            # the intermediate colour on unit0 at its screen position (no
            # UVs); units 1-2 keep their coordinates.
            composite=version>=3 and material>>16==7
            if not isinstance(coords,list) or len(coords)!=3:raise ValueError('Sampler and UV masks disagree')
            if composite:
                if coords[0] or not mask&1 or sum(1<<i for i,c in enumerate(coords) if c)!=mask&6:raise ValueError('Sampler and UV masks disagree')
            elif sum(1<<i for i,c in enumerate(coords) if c)!=mask:raise ValueError('Sampler and UV masks disagree')
        sampling=p['samplers']
        if not isinstance(sampling,list) or len(sampling)!=3:raise ValueError('Native part sampler count')
        prefix.extend(struct.pack('<6I',mesh,material,slot,mask,enum(p['pass'],['opaque','alpha']),index))
        prefix.extend(b''.join(sampler_bytes(s) for s in sampling));prefix.extend(bytes(4));used.add(slot)
    if used!=set(range(len(uniforms))):raise ValueError('Unreferenced native uniform slot')
    for slot in uniforms:
        mapping=0
        if mapped:
            coords=slot['coordinates']
            if not isinstance(coords,list) or len(coords)!=3:raise ValueError('Native coordinate mapping')
            mapping=integer(slot['color_mask'],255)
            if mapping and 'colors' not in requirements:raise ValueError('Missing live colors')
            # Registers 0-2 read as signed values (low byte, positive/negative parts).
            signed=integer(slot.get('signed_mask',0),7)
            if signed&~mapping:raise ValueError('Native signed register outside live colors')
            mapping|=signed<<27
            if type(slot.get('vertex_color',False)) is not bool:raise ValueError('Native vertex color flag')
            if slot.get('vertex_color'):mapping|=1<<20
            if type(slot.get('phase_atlas',False)) is not bool:raise ValueError('Native phase atlas flag')
            if slot.get('phase_atlas'):
                if coords not in ([2,0,0],[2,3,0]) or slot.get('vertex_color'):raise ValueError('Native phase atlas input')
                mapping|=1<<21
            scene=integer(slot.get('scene_inputs',0),12)
            if mapping&128 and not scene&4:raise ValueError('Live material alpha needs a channel declaration')
            if scene&~12 or scene&4 and ('lighting' not in requirements or slot.get('vertex_color')) or scene&8 and 'fog' not in requirements:
                raise ValueError('Missing scene inputs')
            motion=integer(slot.get('motion_code',0),7)
            if 4<=motion<7 and (coords!=[1,0,0] or slot.get('phase_atlas')):
                raise ValueError('Invalid scene sampling inputs')
            if (0<motion<4 or motion==7) and (coords!=[1,2,0] or not slot.get('vertex_color') or slot.get('phase_atlas')):
                raise ValueError('Invalid native motion inputs')
            if type(slot.get('warp_scale7',False)) is not bool:raise ValueError('Native warp scale flag')
            if slot.get('warp_scale7'):
                # Bit 30: the scene read's warp matrix scales by 7 (F_SP104), not 8.
                if motion not in (4,5):raise ValueError('Warp scale flag outside a scene read')
                mapping|=1<<30
            if type(slot.get('indirect_baked',False)) is not bool:raise ValueError('Native baked indirect flag')
            if slot.get('indirect_baked'):
                # Bit 30 without a scene read: the images hold what the
                # material's indirect stages would read, nothing is left to warp.
                if motion or any(slot.get(k) for k in ('phase_atlas','scene_snapshot','depth_snapshot')):raise ValueError('Baked indirect flag beside another recipe')
                mapping|=1<<30
            if type(slot.get('scene_snapshot',False)) is not bool:raise ValueError('Native scene snapshot flag')
            if slot.get('scene_snapshot'):
                # Bit 31: unit 0 reads the game's frame copy (projected or from
                # a UV channel); the runtime binds its frame snapshot there
                # (model_plan.cpp, game_assets.cpp).
                if motion or slot.get('phase_atlas') or not coords[0]:raise ValueError('Scene snapshot outside a sampled unit 0')
                mapping|=1<<31
            if slot.get('depth_snapshot'):
                if not slot.get('scene_snapshot') or coords!=[1,3,0] or signed!=1:
                    raise ValueError('Invalid depth-copy material')
                mapping|=1<<30
            mapping|=(scene<<20)|(motion<<24)
            for i,coord in enumerate(coords):mapping|=integer(coord,8)<<(8+4*i)
            if any(coords) and 'texgen' not in requirements:raise ValueError('Missing live UVs')
        material=integer(slot['material'],0xffffffff if version<3 else 0x7ffff);anchor=integer(slot['anchor'],4096);palette=slot['palette']
        most=16 if version>=4 else 8
        if not material&0xffff and version>=3 or not material or not anchor or not isinstance(palette,list) or not 1<=len(palette)<=most:raise ValueError('Native uniform slot domain')
        palette=[integer(p,65535) for p in palette]
        if not all(palette):raise ValueError('Zero native pose-matrix ID')
        slots.extend(struct.pack('<3I16HI' if version>=4 else '<12I',material,anchor,len(palette),*(palette+[0]*(most-len(palette))),mapping))
    size=48+len(prefix)+len(slots);mask=sum(REQUIREMENTS[r] for r in requirements)
    header=struct.pack('<8s9I',b'DUSKML01',version,size,len(parts),len(uniforms),mask,48,48+len(prefix),len(slots),0)
    payload=prefix+slots
    return header+struct.pack('<I',zlib.crc32(header+payload))+payload
