"""Mac-only original model association -> native model-plan assembly.

Emits entry-queue order, not original draw-buffer sorting or a ready scene.
Version 2 maps colors and coordinates. Live values come from the game.
"""
import hashlib
from forge_core import span as span_of, sum_of
from j3d_native_geometry import sections,span,u16,u32,need,Unsupported,convert as geometry_convert
from j3d_material_source import Tables
from j3d_native_materials import convert as material_convert
from j3d_native_textures import source_images
from j3d_native_samplers import sampler
from native_model_plan import compile_plan
from native_pattern_map import resident_copies, units as pattern_units
import j3d_native_world_mips as world_mips
import native_image_pairs as image_pairs
import native_level_light

FRAME_COPY_SAMPLER={'wrap_s':'clamp','wrap_t':'clamp','magnify':'linear','minify':'linear','mipmap':'nearest','first_level':0,'last_level':0,'lod_bias':0}

def hierarchy(blocks):
    info=blocks.get('INF1');need(info is not None,'Missing source hierarchy')
    span(info,0,24);at=u32(info,20);need(24<=at<=len(info)-4,'Source hierarchy offset')
    joint_count=u16(blocks['JNT1'],8);shape_count=u16(blocks['SHP1'],8);material_count=u16(blocks['MAT3'],8)
    need(0<joint_count<=4096 and shape_count<=4096 and material_count<=4096,'Hierarchy object count bound')
    frames=[{'parent':None,'current':None}];parents={};lists={};owners={};shapes={};shape_owners={};events=[]
    for work in range(32768):
        kind,value=u16(info,at),u16(info,at+2);at+=4;frame=frames[-1];parent=frame['parent']
        if kind==0:
            need(len(frames)==1,'Hierarchy terminates inside child scope');break
        if kind==1:
            need(frame['current'] is not None and len(frames)<129,'Hierarchy child owner/depth')
            frames.append({'parent':frame['current'],'current':frame['current']});continue
        if kind==2:
            need(len(frames)>1,'Hierarchy child-scope underflow');frames.pop();continue
        if kind==16:
            need(value<joint_count and value not in parents,'Hierarchy joint index/duplicate');parents[value]=parent;lists[value]=[];frame['current']=value
        elif kind==17:
            need(parent is not None and value<material_count and value not in owners,'Hierarchy material owner/index/duplicate')
            lists[parent].insert(0,value);owners[value]=parent
        elif kind==18:
            need(parent is not None and value<shape_count and lists[parent],'Hierarchy shape owner/index')
            material=lists[parent][0]
            if material in shapes or value in shape_owners:raise Unsupported('Source shape/material aliases require explicit native instance semantics')
            shapes[material]=value;shape_owners[value]=material
        else:raise Unsupported('Unknown source hierarchy command '+str(kind))
        events.append((kind,value,parent))
    else:raise Unsupported('Source hierarchy work bound exceeded')
    need(parents,'Empty source joint hierarchy')
    # Original J3DModel::entry iterates logical joint index, then its prepended
    # material list. A later draw buffer may change this enqueue order.
    for joint in sorted(lists):
        for material in lists[joint]:
            need(material in shapes,'Attached source material has no shape');events.append(('entry',joint,material,shapes[material]))
    return {'parents':parents,'owners':owners,'shape_owners':shape_owners,'entries':[e[1:] for e in events if e[0]=='entry'],'events':events}

def vertex_primary(table,record,groups):
    # MAT3 color channel 0 stores paired RGB/alpha declarations at indices 0,1.
    if not groups or not all(g['vertex_color'] for g in groups):return False
    if record[2]==255 or not table.get(36,record[2],1)[0]:return False
    for at in (12,14):
        idx=u16(record,at)
        if idx==65535 or table.get(40,idx,8)[:2]!=bytes((0,1)):return False
    return True

class Reaches:
    """How far each shape's vertices reach across and down an image: [least s, greatest s, least t, greatest t].
    made: the document and the facts of geometry_convert, when the caller has them; else worked out when first asked."""
    def __init__(self,data,made=None):self.data,self.made,self.known=data,made,None
    def __call__(self,shape,channel):
        if self.known is None:
            document,facts=self.made or geometry_convert(self.data,packed=False)[::2];self.known={}
            for mesh,group in zip(document['meshes'],facts['meshes']):
                self.known.setdefault(group['source_shape'],[]).append(mesh['vertices'])
        spans=[span_of(vertices,channel) for vertices in self.known.get(shape,())] if channel<3 else []
        if not spans:return [0,1,0,1]
        left,right,top,bottom=zip(*spans);return [min(left),max(right),min(top),max(bottom)]

def world_binds(tree,records,metadata,headers,room=False,roles=None,reaches=None):
    """(image index, BTI header, world use or None, unit, entry) per material binding, in entry order.
    roles: native_level_light.Roles, asked only where levels are chosen."""
    for joint,source_material,shape in tree['entries']:
        row=metadata.get(source_material+1)
        if source_material+1 not in records or row is None:continue
        # A multipass material's extra passes (identifier | k<<16) sample
        # with the same world use as its first pass.
        for identifier,bindings in [(source_material+1,row['bindings'])]+[(p['id'],p['bindings']) for p in row.get('passes',[])]:
            for unit,binding in enumerate(bindings):
                image=binding['image']
                if image>=0 and image+1 in headers:yield image,headers[image+1],world_mips.binding_use(row.get('world_mip_state'),binding,headers[image+1],room,**({'role':roles(identifier,image,binding['coordinate'])} if roles else {}),
                    reach=(lambda channel:reaches(shape,channel)) if reaches else None),unit,identifier

def pair_headers(data,fragments):
    """{image id: BTI header} of the images made of two (native_image_pairs.py)."""
    if not fragments['image_pairs']:return {}
    rows=image_pairs.headers(data)
    return {pair['image']+1:image_pairs.header_of(pair,rows) for pair in fragments['image_pairs']}

def world_mip_requests(data,external_images=None,*,room=False):
    """Images that get generated world levels: j3d_native_textures.convert(world_levels=...)."""
    tree=hierarchy(sections(data))
    _,fragments=material_convert(data,allow_normalized_arithmetic=True,preserve_color_parameters=True,allow_native_temporaries=True,allow_multipass=True)
    records={r['id']:r for r in fragments['records']};metadata={r['id']:r for r in fragments['materials']}
    own={index+1:bti for index,bti,_ in source_images(data,external_images)};headers=own|pair_headers(data,fragments)
    roles=native_level_light.Roles(data,{number-1:bti for number,bti in own.items()})
    binds=[(i,h,u) for i,h,u,_,_ in world_binds(tree,records,metadata,headers,room,roles,Reaches(data))]
    # An image only a texture pattern shows gets the levels its unit would ask for.
    # After the others: it never changes an image shown at rest.
    for unit in pattern_units(data,fragments)[0]:
        use=world_mips.binding_use(unit.material.get('world_mip_state'),unit.binding,role=roles(unit.material['id'],unit.binding['image'],unit.binding['coordinate']))
        binds+=[(n,headers[n+1],use) for n in unit.siblings]
    return world_mips.requests(binds,room=room)

def assemble(data,external_images=None,*,allow_normalized_arithmetic=False,allow_sdk_sampler_model=False,world=None,drawn={}):
    """world: {'levels': {image id: resident levels}, 'references': {image id: alpha reference},
    'room': bool, 'stage': name} from the converted images; None keeps authored levels only.
    drawn: the images whose levels an artist drew, {id: its first level is empty} (j3d_native_world_mips.drawn_sampler)."""
    blocks=sections(data);tree=hierarchy(blocks);document,_,geometry=geometry_convert(data,packed=False)
    material_bytes,fragments=material_convert(data,allow_normalized_arithmetic=allow_normalized_arithmetic,preserve_color_parameters=True,allow_native_temporaries=True,allow_multipass=True)
    records={r['id']:r for r in fragments['records']};metadata={r['id']:r for r in fragments['materials']};sampling={};sampler_receipts=[];headers={}
    for index,bti,details in source_images(data,external_images):
        native,receipt=sampler(bti,details['mip_levels'],allow_sdk_sampler_model=allow_sdk_sampler_model);sampling[index+1]=world_mips.drawn_sampler(native,drawn[index+1]) if index+1 in drawn else native;sampler_receipts.append({'id':index+1,**receipt});headers[index+1]=bti
    names=set(sampling) # texture numbers a pattern can bring
    for identifier,header in pair_headers(data,fragments).items():
        native,receipt=sampler(header,1,allow_sdk_sampler_model=allow_sdk_sampler_model);sampling[identifier]=native;sampler_receipts.append({'id':identifier,**receipt});headers[identifier]=header
    # Per material binding: the GX build's sampler over generated world levels.
    def world_sampler(number,use,image=None):
        # image: the id that is bound for this number, when it is another's.
        header=headers[number+1];image=image or number+1
        return world_mips.sampler(sampling[number+1],header,world['levels'].get(image,header[24]),use,generated_reference=world['references'].get(image),
                                  room=world.get('room',False),stage=world.get('stage'))
    bound={}
    if world:
        for image,header,use,unit,identifier in world_binds(tree,records,metadata,headers,world.get('room',False),reaches=Reaches(data,(document,geometry))):
            bound[identifier,unit]=world_sampler(image,use)
    groups={}
    for group in geometry['meshes']:groups.setdefault(group['source_shape'],[]).append(group)
    table=Tables(blocks['MAT3']);parts=[];uniforms=[];lookup={};correspondence=[];requirements={'poses','ordering'}
    multipass=False
    from native_indirect import frame_copy_images
    import native_barrier
    wall=native_barrier.barrier(data)
    frame_copies=frame_copy_images(data)
    for joint,source_material,shape in tree['entries']:
        identifier=source_material+1
        if identifier not in records:raise Unsupported('Referenced material has no native program: '+str(metadata.get(identifier,{}).get('reason','missing')))
        record=table.get(12,u16(table.get(16,source_material,2),0),332);mode=record[0]
        # One program per pass: the material's own, then the extra passes of
        # a multipass material (j3d_native_materials.multipass), drawn right
        # after it on the same mesh, each with its own uniform slot. Or one
        # for the piece whose vertices have one alpha (fog_in_parts).
        extra=metadata[identifier].get('passes',[]);programs=[(identifier,metadata[identifier]['bindings'])]+[(p['id'],p['bindings']) for p in extra]
        alphas={p['id']:p.get('vertex_alpha') for p in extra}
        multipass|=len(programs)>1
        slots=[]
        for program,bindings in programs:
            fragment=records[program]
            if fragment['requires_fog']:requirements.add('fog')
            # A composite's unit0 is the intermediate colour (no coordinate).
            coords=[0 if b['image']<0 else b['coordinate']+1 for b in bindings]
            if coords:requirements.add('texgen')
            coords.extend([0]*(3-len(coords)))
            color_mask=signed_mask=0;primary=False
            for stage in fragment['stages']:
                for selector in stage.get('constant_bindings',[]):
                    if not selector:continue
                    # Vectors 8-16 are the signed forms of registers 0-2.
                    vector=(selector-1)//4;bit=vector if vector<8 else (vector-8)%3
                    color_mask|=1<<bit
                    if vector>=8:signed_mask|=1<<bit
                for lane in ('rgb','alpha'):
                    fn=stage[lane+'_function']
                    used=1 if fn=='replace' else 3 if fn in ('interpolate','multiplyAdd','addMultiply') else 2
                    if 'primary' in stage[lane][:used]:primary=True
            vertex=primary and vertex_primary(table,record,groups.get(shape,[]))
            # Vector 7 (material alpha, the channel's register alpha) comes
            # from the runtime lighting producer, so a slot that reads it
            # declares the lighting input even when no stage reads PRIMARY.
            lit=(primary and not vertex) or bool(color_mask&128)
            if color_mask&128 and vertex:raise Unsupported('Live material alpha with vertex color')
            if lit:requirements.add('lighting')
            if color_mask:requirements.add('colors')
            # Unit 0 reads the game's frame copy (fbtex_dummy/dummy, the TEX1
            # image itself is never shown) outside the screen-read recipes,
            # through a projection or an MTX2x4 texgen from a UV channel (the
            # screen filters, F_SP118's lake, R_SP01's wall): the runtime
            # binds its frame snapshot there instead.
            generator=bindings[0].get('source_generator',()) if bindings else ()
            snapshot=bool(bindings) and bindings[0]['image'] in frame_copies and not metadata[identifier].get('motion_code',0) and \
                (bindings[0].get('projective',False) or (len(generator)>1 and generator[0]==1 and 4<=generator[1]<=6))
            slots.append((program,fragment,coords,color_mask,signed_mask,lit,vertex,snapshot))
        for group in groups.get(shape,[]):
            need(group.get('alpha_as_colour',False)==metadata[identifier].get('alpha_as_colour',False),'The vertices and their program disagree on where the alpha is')
            palette=tuple(p+1 for p in group['draw_matrix_palette'])
            for program,fragment,coords,color_mask,signed_mask,lit,vertex,snapshot in slots:
                if alphas.get(program)!=group.get('vertex_alpha'):continue
                key=(program,joint+1,palette)
                if key not in lookup:lookup[key]=len(uniforms);uniforms.append({'material':program,'anchor':joint+1,'palette':list(palette),'coordinates':coords,'color_mask':color_mask,**({'signed_mask':signed_mask} if signed_mask else {}),'vertex_color':vertex,'phase_atlas':(wall and identifier==2) or metadata[identifier].get('phase_atlas',False),
                    'motion_code':metadata[identifier].get('motion_code',0),**({'warp_scale7':True} if metadata[identifier].get('warp_scale7') else {}),**({'indirect_baked':True} if metadata[identifier].get('indirect_baked') else {}),**({'scene_snapshot':True} if snapshot else {}),**({'depth_snapshot':True} if metadata[identifier].get('depth_snapshot') else {}),'scene_inputs':(4 if lit else 0)|(8 if fragment['requires_fog'] else 0)})
                samples=[bound.get((program,n),sampling[image]) if image in sampling else {} for n,image in enumerate(fragment['images'])]
                composite=fragment.get('route')=='composite'
                # The intermediate colour, one texel per screen pixel.
                if composite:samples[0]={'wrap_s':'clamp','wrap_t':'clamp','magnify':'nearest','minify':'nearest'}
                # The frame copy's own sampler (m_Do_graphic.cpp createTimg:
                # clamp, linear, one level), which setResTIMG puts in place of
                # the TEX1 header (F_SP118's lake declares repeat) and of any
                # generated world levels: the snapshot has one level.
                if snapshot:samples[0]=dict(FRAME_COPY_SAMPLER)
                if wall and identifier==2:
                    need(fragment['images']==[2,3,0] and coords==[2,3,0],'Barrier bindings changed')
                    samples[0]=dict(FRAME_COPY_SAMPLER,wrap_s='repeat')
                if metadata[identifier].get('depth_snapshot'):
                    samples[1]=dict(FRAME_COPY_SAMPLER,magnify='nearest',minify='nearest')
                for image in fragment['images']:
                    if image and image not in sampling:raise Unsupported('Referenced image has no native sampler')
                if metadata[identifier].get('phase_atlas'):
                    need(fragment['images']==[2,0,0] and coords==[2,0,0],'Native atlas binding mismatch')
                    samples[0]=dict(samples[0],wrap_s='clamp',wrap_t='clamp')
                parts.append({'mesh':group['mesh'],'material':program,'uniform_slot':lookup[key],'sampler_mask':(1 if composite else 0)|sum(1<<n for n,image in enumerate(fragment['images']) if image),
                              'samplers':samples,'pass':'opaque' if mode&3 else 'alpha'})
                correspondence.append({'part':len(parts)-1,'source_joint':joint,'source_material':source_material,'source_shape':shape,'source_group':group['source_group'],**({'material_pass':program>>16} if program>>16 else {})})
    need(parts,'No referenced native triangle geometry')
    # What a texture pattern can bring to each unit, sampled as GX samples it there.
    drawn={p['material'] for p in parts};at_rest={image for program in drawn for image in records[program]['images'] if image}
    copies=resident_copies({n:headers[n] for n in names},at_rest);followers,refused=pattern_units(data,fragments);patterns=[]
    for unit in followers:
        if unit.program not in drawn:continue
        use=world_mips.binding_use(unit.material.get('world_mip_state'),unit.binding)
        patterns.append({'program':unit.program,'unit':unit.unit,'rest':unit.rest,
            'images':{n:world_sampler(n,use,copies.get(n+1)) if world else sampling[n+1] for n in ({*unit.siblings}|{image-1 for image in copies})-{unit.rest}}})
    # Version 3 when a uniform material ID carries a pass index, 4 when a slot
    # has more than eight matrices (older runtimes refuse either).
    version=4 if any(len(u['palette'])>8 for u in uniforms) else 3 if multipass else 2
    plan={'schema':'dusklight-native-model-plan/%d'%version,'parts':parts,'uniforms':uniforms,'requirements':sorted(requirements)}
    native=compile_plan(plan)
    referenced={p['mesh'] for p in parts};referenced_poses={m for u in uniforms for m in u['palette']};pose_map=[]
    for n,m in enumerate(geometry['draw_matrices']):
        if n+1 in referenced_poses and not m['weighted_envelope']:need(m['pose_index'] in tree['parents'],'Referenced rigid pose joint is outside the hierarchy')
        pose_map.append({'native_matrix':n+1,'source':m})
    receipt={'source_sha256':sum_of(data),'native_plan_sha256':hashlib.sha256(native).hexdigest(),'parts':len(parts),'uniform_slots':len(uniforms),
        'source_correspondence':correspondence,'source_joint_parents':tree['parents'],'source_transform_style':u16(blocks['INF1'],8)&15,'pose_matrix_correspondence':pose_map,'samplers':sampler_receipts,
        'patterns':patterns,'patterns_refused':[r for r in refused if r[0] in drawn],'resident_copies':copies,
        'unused_native_meshes':[m['mesh'] for m in geometry['meshes'] if m['mesh'] not in referenced],
        'source_order':'logical joint index, prepended material list, shape group order; before draw-buffer sorting',
        'final_render_order_converted':False,'pose_producers_converted':False,'texgen_lighting_producers_converted':False,'rendering_ready':False}
    return plan,native,receipt
