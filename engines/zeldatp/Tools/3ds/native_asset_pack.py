"""Mac-only assembly of source-identified native resource banks; no GX output."""
from native_mesh_pack import MAX_MODEL_PARTS
import hashlib
import struct
import zlib
from native_material_pack import integer

MAX_BYTES=16<<20

def identity(source):
    if not isinstance(source,bytes) or not 32<=len(source)<=16<<20 or source[:8] not in (b'J3D2bmd2',b'J3D2bmd3',b'J3D2bdl3',b'J3D2bdl4') or struct.unpack_from('>I',source,8)[0]!=len(source):
        raise ValueError('Original source extent/header')
    return hashlib.sha256(source).digest()

class SharedImage(bytes):
    """A standalone BTI cut from another model's TEX1 (mDoExt_setupShareTexture).

    share_slots: every texture index of the shared model whose name equals the
    slot's name, ascending (the game copies each in turn; the last one stays).
    share_sha256/share_bytes: the shared model's own source identity."""
    def __new__(cls,resource,share_slots,share_sha256,share_bytes):
        self=super().__new__(cls,resource)
        self.share_slots=tuple(share_slots);self.share_sha256=bytes(share_sha256);self.share_bytes=int(share_bytes)
        return self

def resolve_identity(source, dependencies):
    """The identity the console computes after the game resolves the model's
    external textures (platforms/3ds/native/game_source.cpp includeStageImage,
    includeShareImage), in the game's slot order."""
    digest=identity(source)
    previous=-1
    kinds=set()
    for slot,resource in dependencies:
        if not previous<slot<4096 or not 32<=len(resource)<=16<<20:
            raise ValueError('Invalid stage texture order or extent')
        if isinstance(resource,SharedImage):
            kinds.add('share')
            if not resource.share_slots or len(resource.share_sha256)!=32 or not 32<=resource.share_bytes<=16<<20:
                raise ValueError('Invalid shared texture identity')
            for shared in resource.share_slots:
                if not 0<=shared<4096:raise ValueError('Invalid shared texture slot')
                digest=hashlib.sha256(b'DLSHR001'+digest+struct.pack('<HH',slot,shared)+resource.share_sha256+struct.pack('<I',resource.share_bytes)).digest()
        else:
            kinds.add('stage')
            digest=hashlib.sha256(b'DLSTG001'+digest+struct.pack('<HI',slot,len(resource))+resource).digest()
        previous=slot
    # The game resolves one model either from a shared model or from the stage.
    if len(kinds)>1:raise ValueError('Mixed shared and stage texture providers')
    return digest

def compile_asset(source,meshes,images,materials,plan,shapes,*,external_context_required=False,dependencies=(),deform=b'',patterns=b''):
    """Banks must be immutable outputs of the same source conversion.

    This generic container checks native bank signatures/lengths and binds their
    exact bytes; conversion provenance must also be retained by the caller.
    The console performs the full existing native bank validation before upload.
    deform: the map of a blend-shape model (native_deform_map.compile_map);
    patterns: the map of a model whose textures a BTP swaps (native_pattern_map).
    An envelope without them has the same bytes as before the sections existed.
    The level map comes after the conversion (with_levels).
    """
    digest=resolve_identity(source,dependencies)
    if type(external_context_required) is not bool:raise ValueError('Native texture-context flag')
    for bank,magic,optional in [(meshes,b'DUSKPN01',False),(images,b'DUSKTX01',True),(materials,b'DUSKMT01',False),(plan,b'DUSKML01',False),(deform,b'DUSKDM01',True),(patterns,b'DUSKTP01',True)]:
        if optional and bank==b'':continue
        if not isinstance(bank,bytes) or len(bank)<32 or bank[:8]!=magic or struct.unpack_from('<I',bank,12)[0]!=len(bank):raise ValueError('Native bank header/extent')
    count=struct.unpack_from('<I',plan,16)[0]
    if not isinstance(shapes,list) or not 1<=count<=MAX_MODEL_PARTS or len(shapes)!=count:raise ValueError('Native shape ownership count')
    shape_bytes=b''.join(struct.pack('<I',integer(s,4095)) for s in shapes)
    header=bytearray(128);header[:8]=b'DUSKNA01';struct.pack_into('<4I',header,8,1,0,len(source),count);header[24:56]=digest
    struct.pack_into('<I',header,96,int(external_context_required))
    payload=bytearray()
    for n,bank in enumerate([meshes,images,materials,plan,shape_bytes]):
        struct.pack_into('<2I',header,56+n*8,128+len(payload),len(bank));payload.extend(bank);payload.extend(bytes((-len(payload))%16))
    for at,bank in ((100,deform),(108,patterns)):
        if bank:struct.pack_into('<2I',header,at,128+len(payload),len(bank));payload.extend(bank);payload.extend(bytes((-len(payload))%16))
    return seal(header,payload)

def with_levels(asset,levels):
    """The envelope with this level map (native_mesh_levels.compile_map), its last section, or with none (b'')."""
    if asset[:8]!=b'DUSKNA01' or struct.unpack_from('<I',asset,12)[0]!=len(asset):raise ValueError('Native asset header/extent')
    header,at=bytearray(asset[:128]),struct.unpack_from('<I',asset,116)[0]
    payload=bytearray(asset[128:at or len(asset)])
    struct.pack_into('<2I',header,116,128+len(payload) if levels else 0,len(levels))
    payload+=levels+bytes((-len(levels))%16)
    return seal(header,payload)

def seal(header,payload):
    size=128+len(payload)
    if size>MAX_BYTES:raise ValueError('Native asset staging bound')
    struct.pack_into('<I',header,12,size);struct.pack_into('<I',header,124,zlib.crc32(header[:124]+payload))
    return bytes(header+payload)
