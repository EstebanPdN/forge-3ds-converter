#!/usr/bin/env python3
"""Compile/run native contracts and backend with SDK substitutes; never Azahar."""
from concurrent.futures import ThreadPoolExecutor
import sys
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import shutil

ROOT=Path(__file__).resolve().parents[2]

sys.path.insert(0,str(Path(__file__).resolve().parent))  # sibling modules, also under -I


def compile_units(command,folder,jobs=6,built=None,changed=None):
    """The build of `command` with its units compiled side by side: one after another they take four times as long.
    built, changed: the units of an earlier build of the same sources, and the one .cpp that differs from them."""
    folder.mkdir(parents=True,exist_ok=True)
    options=[a for a in command[:-2] if not a.endswith('.cpp')];units=[a for a in command[:-2] if a.endswith('.cpp')]
    flags=[a for a in options if not a.startswith('-Wl,')]
    again=[built is None or Path(unit).name==changed for unit in units]
    objects=[(folder if new else built)/f'{n}-{Path(unit).stem}.o' for n,(unit,new) in enumerate(zip(units,again))]
    def one(unit,target):
        return subprocess.run([*flags,'-c',unit,'-o',str(target)],text=True,capture_output=True,timeout=600)
    with ThreadPoolExecutor(jobs) as pool:runs=list(pool.map(one,*zip(*((u,o) for u,o,new in zip(units,objects,again) if new))))
    failed=next((r for r in runs if r.returncode),None)
    if failed:return failed
    linked=subprocess.run([*options,*map(str,objects),*command[-2:]],text=True,capture_output=True,timeout=600)
    linked.stdout=''.join(r.stdout for r in runs)+linked.stdout;linked.stderr=''.join(r.stderr for r in runs)+linked.stderr
    return linked

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--negative-controls',action='store_true')
    parser.add_argument('--control',action='append',default=[],metavar='NAME',help='Only this negative control (repeatable)')
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    sdk=Path(os.environ.get('DEVKITPRO',Path.home()/'devkitpro'))
    native=ROOT/'Source/platforms/3ds'
    sources=[native/'native/contracts.cpp',native/'native/renderer.cpp',native/'native/quad_batch.cpp',native/'native/pack.cpp',native/'native/texture_pack.cpp',native/'native/material_pack.cpp',native/'native/model.cpp',native/'native/model_plan.cpp',native/'native/scene.cpp',native/'native/pose.cpp',native/'native/game_draw.cpp',native/'native/foliage.cpp',native/'native/sky.cpp',native/'native/game_source.cpp',native/'native/asset_pack.cpp',native/'native/game_assets.cpp',native/'native/model_loader.cpp',native/'native/camera.cpp',native/'native/image_cache.cpp',native/'native/source_material.cpp',native/'native/flat_programs.cpp',native/'native/look_bank.cpp',native/'native/image_bank.cpp',native/'native/image_pack.cpp',native/'runtime/resource_archive.cpp',native/'runtime/data_file.cpp',native/'tests/native_engine_test.cpp']
    files=sources+[native/'native/flat_programs.hpp',native/'native/flat_programs.inc',native/'native/look_bank.hpp',native/'native/look_bank_builtin.inc',ROOT/'Tools/3ds/native_look_bank.py',ROOT/'Tools/3ds/native_look_shapes.py',ROOT/'Tools/3ds/native_look_fixture.py',native/'native/source_material.hpp',ROOT/'Tools/3ds/native_flat_programs.py',native/'native/contracts.hpp',native/'native/renderer.hpp',native/'native/quad_batch.hpp',native/'native/pack.hpp',native/'native/texture_pack.hpp',native/'native/scene.v.pica',native/'native/scene_rigid.v.pica',native/'tests/native_engine_stubs/citro3d.h',Path(__file__).resolve(),ROOT/'Tools/3ds/native_mesh_pack.py',ROOT/'Tools/3ds/test_native_pack.py',ROOT/'Tools/3ds/native_texture_pack.py',ROOT/'Tools/3ds/test_native_texture_pack.py']
    files.extend([native/'runtime/data_file.hpp',native/'runtime/lz4_block.hpp',native/'native/bank_bytes.hpp',native/'native/image_bank.hpp',native/'native/image_pack.hpp',native/'native/image_reach.hpp',native/'native/image_cache.hpp',native/'tests/image_bank_test.cpp',ROOT/'Tools/3ds/image_bank_write.hpp',native/'runtime/texture_gx.cpp',native/'runtime/pretexture_store.cpp'])
    files.extend([native/'native/scene_uv.v.pica',native/'native/scene_rigid_uv.v.pica'])
    files.extend([native/'native/scene_projective.v.pica',native/'native/scene_rigid_projective.v.pica'])
    files.extend([native/'native/fast_world.hpp',native/'native/light_rows.hpp',native/'native/model_profile.hpp',native/'native/pica_direct.hpp',native/'native/video_images.hpp',native/'tests/native_engine_stubs/c3d_model.hpp'])
    files.extend([native/'native/material_pack.hpp',ROOT/'Tools/3ds/native_material_pack.py',ROOT/'Tools/3ds/test_native_material_pack.py'])
    files.extend([ROOT/'Tools/3ds'/name for name in ['j3d_native_materials.py','j3d_material_source.py','test_j3d_native_materials.py','j3d_native_geometry.py']])
    files.append(ROOT/'Tools/3ds/test_native_material_parameters.py')
    files.append(ROOT/'Tools/3ds/test_native_material_temporaries.py')
    files.extend([native/'native/mesh_visibility.hpp',native/'native/snapshot_layout.hpp',native/'native/game_draw.hpp',native/'native/game_draw_api.hpp',ROOT/'Tools/3ds/native_game_packet_fixture.py',ROOT/'Source/libs/JSystem/src/J3DGraphBase/J3DPacket.cpp',ROOT/'Source/libs/JSystem/src/J3DGraphBase/J3DNativePass.h',native/'native/model.hpp',native/'native/scene.hpp',native/'native/pose.hpp',ROOT/'Tools/3ds/native_pose_pack.py',ROOT/'Tools/3ds/test_native_pose.py'])
    files.extend([native/'native'/p for p in ['game_source.hpp','deform_map.hpp','pattern_map.hpp','level_map.hpp','level_choice.hpp','asset_pack.hpp','game_assets.hpp','model_plan.hpp','cooked_model.hpp','model_loader.hpp','model_queue.hpp','model_requests.hpp']]+[native/'runtime/data_file.hpp',native/'runtime/lz4_block.hpp'])
    files.extend([ROOT/'Tools/3ds'/p for p in ['native_asset_pack.py','native_model_plan.py','native_pattern_map.py']])
    files.extend([ROOT/'Tools/3ds/native_game_source_fixture.py',native/'tests/native_game_assets_cases.hpp',ROOT/'Source/src/d/d_resorce.cpp',ROOT/'Source/libs/JSystem/src/J3DGraphAnimator/J3DModel.cpp'])
    files.extend([native/'native/normal_coordinates.hpp',native/'native/signed_sum.hpp',native/'native/packed_uniforms.hpp',native/'native/shape_material.hpp',native/'tests/native_repeat_cases.hpp',native/'tests/native_video_cases.hpp',native/'tests/native_index_cases.hpp',native/'native/lines.hpp',native/'tests/native_line_cases.hpp',native/'tests/native_part_cases.hpp',native/'native/instance_hints.hpp',native/'tests/native_first_use_cases.hpp',native/'tests/native_copy_cases.hpp',native/'tests/native_instance_cases.hpp',native/'tests/native_unseen_cases.hpp',native/'native/shape_bounds.hpp',native/'tests/native_pattern_cases.hpp',native/'tests/native_dissolve_cases.hpp',native/'tests/native_written_cases.hpp'])
    files.extend([native/'tests/native_values_cases.hpp',ROOT/'Source/libs/JSystem/include/JSystem/J3DGraphBase/J3DNativeValues.h',
                  ROOT/'Source/libs/JSystem/include/JSystem/J3DGraphAnimator/J3DModelData.h',ROOT/'Source/libs/JSystem/src/J3DGraphAnimator/J3DJoint.cpp',
                  ROOT/'Source/include/d/d_kankyo_tev_str.h',ROOT/'Source/src/d/d_kankyo.cpp'])
    files.extend([native/'native/camera.hpp',ROOT/'Tools/3ds/native_camera_fixture.py',native/'tests/native_camera_cases.hpp',ROOT/'Source/libs/dolphin/src/mtx/mtx44.c',ROOT/'Source/src/m_Do/m_Do_graphic.cpp'])
    files.extend(p for p in [ROOT/'Upstream/extracted/citro3d-1.7.1/source/maths'/n for n in ['mtx_persptilt.c','mtx_orthotilt.c']] if p.is_file())
    before={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    # The fixed 2D looks: the checked-in table equals a fresh offline lowering
    # (and every program matches the GX TEV reference).
    subprocess.run([sys.executable,'-I',str(ROOT/'Tools/3ds/native_flat_programs.py'),'--check'],check=True)
    # The code-written looks: the built-in bank equals a fresh conversion, and
    # the host test reads the Mac's keys of every program (native_look_fixture.py).
    subprocess.run([sys.executable,'-I',str(ROOT/'Tools/3ds/native_look_shapes.py'),'--check'],check=True)
    from native_look_fixture import write as write_look_cases
    write_look_cases(out/'native_look_cases.hpp')
    from test_native_pack import fixture
    from native_mesh_pack import compile_pack
    fixture_path=out/'native-fixture.pica';fixture_path.write_bytes(compile_pack(fixture()))
    from test_native_texture_pack import fixture as texture_fixture
    from native_texture_pack import compile_images
    texture_path=out/'native-texture-fixture.dnt';texture_path.write_bytes(compile_images(texture_fixture()))
    from test_native_material_pack import fixture as material_fixture
    from native_material_pack import compile_materials
    from test_native_material_parameters import fixture as parameters_fixture
    model_stage={'rgb':['texture0','constant','primary'],'alpha':['texture0','constant','primary'],'rgb_function':'modulate','alpha_function':'modulate','constant_bindings':[1,2,3,4]}
    model_records=[{'id':23,'images':[1,0,0],'stages':[model_stage]}, {'id':29,'stages':[{}]},
        {'id':37,'images':[1,0,0],'stages':[model_stage],'initial_snapshot_only':True},
        {'id':41,'images':[1,0,0],'stages':[model_stage],'requires_fog':True},
        {'id':43,'images':[99,0,0],'stages':[model_stage]},
        {'id':47,'stages':[{}],'depth_test':False,'depth_write':False}]
    # Link's materials that dissolve in a portal, as converted: al_pod_m,
    # al_SWA_m, al_SWM_m, al_eyeballL_m. The last adds a register to its image.
    def stage(rgb,alpha,bindings=(0,0,0,0),scale=0,constant=0xffffffff):
        lane=lambda x:(x[0],[*x[1:],*['primary']*(4-len(x))])
        (f,a),(g,b)=lane(rgb),lane(alpha)
        return {'rgb_function':f,'rgb':a,'alpha_function':g,'alpha':b,'constant_bindings':list(bindings),'rgb_scale':scale,'constant':constant}
    keep=('replace','previous');cut={'alpha':'greaterEqual','alpha_reference':128}
    model_records+=[
        {'id':53,'images':[1,0,0],'requires_fog':True,'cull':'front','stages':[
            stage(('interpolate','texture0','constant','primary'),('modulate','constant','texture0'),(13,14,15,28)),stage(('add','constant','previous'),keep,(1,2,3,0),2)]},
        {'id':59,'images':[1,2,0],'requires_fog':True,'cull':'front',**cut,'buffer_rgb_mask':2,'stages':[
            stage(('interpolate','texture0','constant','primary'),('modulate','constant','primary'),(13,14,15,28)),stage(('add','constant','previous'),keep,(1,2,3,0),2),
            stage(('modulate','previous','texture1'),keep),stage(('add','buffer','previous'),keep)]},
        {'id':61,'images':[1,2,0],'cull':'front',**cut,'buffer_rgb_mask':4,'stages':[
            stage(('interpolate','texture1','constant','primary'),('modulate','constant','texture1'),(13,14,15,28)),stage(('add','previous','constant'),keep,(45,46,47,0)),
            stage(('subtract','previous','constant'),keep,(57,58,59,0),2),stage(('interpolate','constant','primary','texture0'),keep,constant=0xff808080),
            stage(('add','buffer','previous'),keep)]},
        {'id':67,'images':[1,2,3],'requires_fog':True,'cull':'front','buffer_rgb_mask':4,'stages':[
            stage(('modulate','texture2','primary'),('replace','constant'),(0,0,0,28)),stage(('add','constant','previous'),keep,(5,6,7,0)),stage(('modulate','texture0','previous'),keep),
            stage(('modulate','primary','texture1'),keep),stage(('add','buffer','previous'),keep,scale=2)]},
        {'id':71,'images':[1,0,0],'requires_fog':True,'stages':[stage(('add','texture0','constant'),('modulate','constant','texture0'),(1,2,3,28),1)]}]
    # Models whose actors write blend and Z mode (native_written_cases.hpp):
    # blended without a depth write, by the image's alpha and by K colour 3
    # alone, opaque with an alpha test, blended with a depth write, a floor.
    over={'blend':'custom','custom_blend':{'color_source':'sourceAlpha','color_destination':'oneMinusSourceAlpha','alpha_source':'sourceAlpha','alpha_destination':'oneMinusSourceAlpha'}}
    tinted=lambda alpha,bindings:{'images':[1,0,0],'stages':[stage(('modulate','texture0','constant'),alpha,bindings)]}
    imaged=('modulate','texture0','constant')
    model_records+=[
        {'id':73,**tinted(imaged,(13,14,15,28)),**over,'depth_write':False,'alpha':'greaterEqual','alpha_reference':1},
        {'id':79,**tinted(('replace','constant'),(13,14,15,28)),**over,'depth_write':False},
        {'id':83,**tinted(imaged,(13,14,15,28)),'blend':'custom',**cut},
        {'id':89,**tinted(imaged,(13,14,15,28)),**over},
        {'id':97,**tinted(imaged,(13,14,15,4)),**over,'depth_write':False}]
    material_path=out/'native-material-fixture.dnm';material_path.write_bytes(compile_materials(material_fixture()+parameters_fixture()+model_records))
    from test_j3d_native_materials import source_fixture
    from j3d_native_materials import convert as compile_source_materials
    source_material_path=out/'source-compiled-material-fixture.dnm';source_material_path.write_bytes(compile_source_materials(source_fixture(),allow_normalized_arithmetic=True,specialize_initial_constants=True)[0])
    from test_native_material_temporaries import fixture as buffered_fixture
    buffered_path=out/'native-buffered-material-fixture.dnm';buffered_path.write_bytes(compile_materials([buffered_fixture()[1]]))
    from test_native_pose import fixture as pose_fixture
    from native_pose_pack import compile_pose
    pose_path=out/'native-pose-fixture.dps';pose_path.write_bytes(compile_pose(pose_fixture()))
    from native_game_packet_fixture import generate
    (out/'native_game_packet_fixture.hpp').write_text(generate())
    from native_game_source_fixture import generate as source_fixture_header
    (out/'native_game_source_fixture.hpp').write_text(source_fixture_header())
    from native_camera_fixture import generate as camera_header
    camera_text,camera_sdk=camera_header();(out/'native_camera_fixture.hpp').write_text(camera_text)
    from native_asset_pack import compile_asset,identity
    from native_model_plan import compile_plan
    asset_dir=out/'asset-fixture';asset_dir.mkdir(exist_ok=True)
    for size in [32,55,56,63,64,65,97,128,1024,4096]:
        source=bytearray((n*17+3)%256 for n in range(size));source[:8]=b'J3D2bmd3';source[8:12]=size.to_bytes(4,'big');source=bytes(source)
        (asset_dir/(str(size)+'.source')).write_bytes(source);(asset_dir/(str(size)+'.sha256')).write_bytes(hashlib.sha256(source).digest())
    source=(asset_dir/'97.source').read_bytes()
    base={'mesh':3,'material':23,'uniform_slot':0,'sampler_mask':1,'samplers':[{}, {}, {}],'pass':'opaque'}
    plan={'schema':'dusklight-native-model-plan/1','requirements':['poses','colors'],'parts':[base,{**base,'mesh':17,'uniform_slot':1},{**base,'material':29,'sampler_mask':0}],
          'uniforms':[{'material':23,'anchor':1,'palette':[1,2,3]},{'material':23,'anchor':1,'palette':[1,2,3]}]}
    # The untextured third part uses a distinct slot/material, matching offline ownership.
    plan['parts'][2]['uniform_slot']=2;plan['uniforms'].append({'material':29,'anchor':1,'palette':[1,2,3]})
    packed=compile_asset(source,fixture_path.read_bytes(),texture_path.read_bytes(),material_path.read_bytes(),compile_plan(plan),[5,5,8])
    (asset_dir/(identity(source).hex()+'.dna')).write_bytes(packed)
    # The second slot repeats the first one's material, the third reads another texture coordinate.
    twin=(asset_dir/'128.source').read_bytes();textured={'material':23,'anchor':1,'palette':[1,2,3],'coordinates':[1,0,0],'color_mask':1}
    plan={'schema':'dusklight-native-model-plan/2','requirements':['poses','texgen','colors'],
          'parts':[base,{**base,'mesh':17,'uniform_slot':1},{**base,'uniform_slot':2},{**base,'material':29,'sampler_mask':0,'uniform_slot':3}],
          'uniforms':[textured,{**textured,'palette':[3,1,2]},{**textured,'coordinates':[2,0,0]},{'material':29,'anchor':1,'palette':[1,2,3],'coordinates':[0,0,0],'color_mask':0}]}
    packed=compile_asset(twin,fixture_path.read_bytes(),texture_path.read_bytes(),material_path.read_bytes(),compile_plan(plan),[5,5,5,8])
    (asset_dir/(identity(twin).hex()+'.dna')).write_bytes(packed)
    # One matrix a vertex (native_game_assets_cases.hpp): sixteen matrices in one
    # part, which only plan version 4 holds, two with few and many indices, one.
    def rigid(identifier,matrices,indices):
        corners=max(3,matrices)
        return {'id':identifier,'vertices':[{'position':[float(i%2),float(i//2%2),0],'bones':[i%matrices,0,0,0]} for i in range(corners)],
                'indices':[(i+i//3)%corners for i in range(indices)]}
    wide=(asset_dir/'1024.source').read_bytes();shapes=[(16,48),(2,128-128%3),(2,129),(1,3)]
    plan={'schema':'dusklight-native-model-plan/4','requirements':['poses'],
          'parts':[{**base,'mesh':n+1,'material':29,'sampler_mask':0,'uniform_slot':n} for n in range(len(shapes))],
          'uniforms':[{'material':29,'anchor':1,'palette':list(range(100,100+count)),'coordinates':[0,0,0],'color_mask':0} for count,_ in shapes]}
    packed=compile_asset(wide,compile_pack({'schema':'dusklight-native-mesh/1','meshes':[rigid(n+1,*s) for n,s in enumerate(shapes)]}),
                         texture_path.read_bytes(),material_path.read_bytes(),compile_plan(plan),[5]*len(shapes))
    (asset_dir/(identity(wide).hex()+'.dna')).write_bytes(packed)
    # A model whose image number 0 a texture pattern can change to 1 or 4 (native_pattern_cases.hpp).
    from native_pattern_map import compile_map
    shown={1:{'wrap_s':'repeat','wrap_t':'mirror'},4:{'magnify':'nearest','mipmap':'linear','last_level':1}}
    patterns=compile_map([{'program':23,'unit':0,'rest':0,'images':shown},{'program':53,'unit':1,'rest':0,'images':shown}],{n:n for n in range(1,7)})
    pattern_materials=compile_materials([model_records[0],model_records[1],
        {'id':53,'images':[6,1,0],'stages':[{**model_stage,'rgb':['texture0','texture1','primary'],'alpha':['texture0','texture1','primary'],'constant_bindings':[0]*4}]}])
    plan={'schema':'dusklight-native-model-plan/1','requirements':['poses','colors'],
          'parts':[base,{**base,'mesh':17,'material':53,'uniform_slot':1,'sampler_mask':3},{**base,'material':29,'sampler_mask':0,'uniform_slot':2}],
          'uniforms':[{'material':m,'anchor':1,'palette':[1,2,3]} for m in (23,53,29)]}
    changing=(asset_dir/'64.source').read_bytes()
    for name,section in ((identity(changing).hex()+'.dna',patterns),('64.old',b'')):
        (asset_dir/name).write_bytes(compile_asset(changing,fixture_path.read_bytes(),texture_path.read_bytes(),pattern_materials,compile_plan(plan),[5,5,8],patterns=section))
    command=['clang++','-std=c++20','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer','-DDUSK_TEST_ZERO_UV=1',
             '-DDUSK_TEST_SHAPE_MATERIAL=1','-DDUSK_TEST_ORDERED_STRIP=1','-I'+str(out),'-I'+str(native/'tests/native_engine_stubs'),'-I'+str(native),'-I'+str(sdk/'libctru/include'),*map(str,sources),'-o',str(out/'native-engine-test')]
    receipt={'scope':'Host SDK substitutes, not PICA execution, hardware correctness or performance','status':'running','command':command,'camera_sdk_source_oracle':camera_sdk}
    try:
        built=compile_units(command,out/'units')
        (out/'host-build.log').write_text(built.stdout+built.stderr);built.check_returncode()
        # Twice: through Citro3D's own emission, then through the native direct
        # command writer (native/pica_direct.hpp). The modelled command reader
        # hashes every register and uniform row at each draw; both lists must match.
        logs={}
        for mode in ('0','1'):
            logs[mode]=out/f'direct-{mode}.log'
            run=subprocess.run([str(out/'native-engine-test'),str(fixture_path),str(texture_path),str(material_path),str(source_material_path),str(buffered_path),str(pose_path),str(asset_dir)],text=True,capture_output=True,timeout=60,
                env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1','DUSK_DIRECT':mode,'DUSK_ACCESS':'0','DUSK_DIRECT_LOG':str(logs[mode])})
            (out/f'host-run-direct-{mode}.log').write_text(run.stdout+run.stderr);run.check_returncode()
            if mode=='0':print(run.stdout,end='')
        citro,direct=(logs[m].read_text().splitlines() for m in ('0','1'))
        if len(citro)<3 or citro[0]!=direct[0] or citro[2:]!=direct[2:]:
            raise RuntimeError('direct PICA commands left a different register state than Citro3D')
        words=lambda line:dict(zip(line.split()[1::2],map(int,line.split()[2::2])))
        receipt['direct_commands']={'draws':int(citro[0].split()[1]),'citro3d_words':words(citro[1]),'direct_words':words(direct[1])}
        print(f"PASS direct PICA commands: {citro[0].split()[1]} draws leave the same registers and uniform rows as Citro3D; words {sum(words(direct[1]).values())} vs {sum(words(citro[1]).values())}")
        # The former search for what a draw changed (pica_direct.hpp everyWord):
        # the same words of each group and the same registers at every draw.
        log=out/'direct-every-word.log'
        run=subprocess.run([str(out/'native-engine-test'),str(fixture_path),str(texture_path),str(material_path),str(source_material_path),str(buffered_path),str(pose_path),str(asset_dir)],text=True,capture_output=True,timeout=60,
            env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1','DUSK_DIRECT':'1','DUSK_EVERY_WORD':'1','DUSK_ACCESS':'0','DUSK_DIRECT_LOG':str(log)})
        (out/'host-run-every-word.log').write_text(run.stdout+run.stderr);run.check_returncode()
        if log.read_text().splitlines()!=direct:raise RuntimeError('the former search for changed words sends others')
        print('PASS changed words: the search by words sends what the search of all of them sent')
        # What a draw reads and writes of the picture turned off where its state
        # says it is not needed (native/pica_direct.hpp accessWords): the same
        # registers and rows otherwise, and the model of the PICA judges every
        # draw's access from its blend, mask and depth registers.
        receipt['access']={}
        for level in ('1','2','3'):
            log=out/f'direct-access-{level}.log'
            run=subprocess.run([str(out/'native-engine-test'),str(fixture_path),str(texture_path),str(material_path),str(source_material_path),str(buffered_path),str(pose_path),str(asset_dir)],text=True,capture_output=True,timeout=60,
                env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1','DUSK_DIRECT':'1','DUSK_ACCESS':level,'DUSK_DIRECT_LOG':str(log)})
            (out/f'host-run-access-{level}.log').write_text(run.stdout+run.stderr);run.check_returncode()
            lines=log.read_text().splitlines();counts=words(lines[0]);receipt['access'][level]=counts
            if lines[1]!=direct[0] or lines[3:]!=direct[2:]:raise RuntimeError(f'access level {level} left a different register state')
            if not (counts['color-unread'] if level!='1' else counts['depth-kept']):raise RuntimeError(f'access level {level} turned nothing off')
        print(f"PASS picture access: levels 1 to 3 leave the same registers; of {direct[0].split()[1]} draws {counts['color-unread']} of {counts['could-color-unread']} that can read no colour and {counts['depth-kept']} of {counts['could-depth-kept']} write no depth, none without what it needs")
        # Every mesh read from its copy in VRAM (renderer.hpp videoMeshes): the
        # stand-in's draws check that the bytes are there, for every kind of mesh.
        # Without DUSK_MESHES they are read where they were (meshCopies).
        def mesh_copies(test,inputs,log,kinds):
            run=subprocess.run([str(out/test),*inputs],text=True,capture_output=True,timeout=60,
                env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1','DUSK_MESHES':'1'})
            (out/log).write_text(run.stdout+run.stderr);run.check_returncode()
            counts=words(next(line for line in run.stdout.splitlines() if line.startswith('COPIES ')))
            if missing:=[k for k in kinds if not counts[k]]:raise RuntimeError(f'{test}: no mesh was drawn from its copy with '+', '.join(missing))
            return counts
        receipt['mesh_copies']=mesh_copies('native-engine-test',[str(f) for f in (fixture_path,texture_path,material_path,source_material_path,buffered_path,pose_path,asset_dir)],
                                           'host-run-mesh-copies.log',('draws','compact','samples','streams','own-list'))
        print(f"PASS every mesh from its copy: {receipt['mesh_copies']['draws']} draws read a copy in VRAM, among them compact vertices, and vertices beside motion samples, streams of the processor and lists cut to what shows that stay in linear memory")
        # The diagnostic build (its own main: the A/B "fastworld" program's
        # slot and its bool and i0 words), again through both emitters. Its
        # other tests are the regular build's, hence unused there.
        diagnostic=[*command[:7],'-Wno-unused-function','-DDUSK_GAME_DIAGNOSTICS=1',*command[7:-1],str(out/'native-engine-diagnostic-test')]
        if sys.platform=='darwin':diagnostic[-2:-2]=['-Wl,-U,_duskNativeDetail','-Wl,-U,_duskChangedBank'] # weak, linked into diagnostic images only
        receipt['diagnostic_command']=diagnostic
        built=compile_units(diagnostic,out/'diagnostic-units')
        (out/'host-diagnostic-build.log').write_text(built.stdout+built.stderr);built.check_returncode()
        for mode in ('0','1'):
            logs[mode]=out/f'diagnostic-direct-{mode}.log'
            run=subprocess.run([str(out/'native-engine-diagnostic-test')],text=True,capture_output=True,timeout=60,
                env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1','DUSK_DIRECT':mode,'DUSK_ACCESS':'0','DUSK_DIRECT_LOG':str(logs[mode])})
            (out/f'host-diagnostic-run-direct-{mode}.log').write_text(run.stdout+run.stderr);run.check_returncode()
            if mode=='0':print(run.stdout,end='')
        citro,direct=(logs[m].read_text().splitlines() for m in ('0','1'))
        if len(citro)<3 or citro[0]!=direct[0] or citro[2:]!=direct[2:]:
            raise RuntimeError('diagnostic build: direct PICA commands left a different register state than Citro3D')
        receipt['diagnostic_mesh_copies']=mesh_copies('native-engine-diagnostic-test',[],'host-diagnostic-run-mesh-copies.log',('draws',))
        receipt['diagnostic_direct_commands']={'draws':int(citro[0].split()[1]),'citro3d_words':words(citro[1]),'direct_words':words(direct[1])}
        print(f"PASS diagnostic build direct PICA commands: {citro[0].split()[1]} draws leave the same registers, uniform rows, bools and i0 as Citro3D")
        # The image bank and the console packers against the GX decoder they replace.
        image_command=['clang++','-std=c++20','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-omit-frame-pointer',
                       str(native/'tests/image_bank_test.cpp'),*(str(native/p) for p in ['runtime/texture_gx.cpp','runtime/pretexture_store.cpp','native/image_bank.cpp','native/image_pack.cpp']),
                       '-o',str(out/'image-bank-test')]
        built=subprocess.run(image_command,text=True,capture_output=True,timeout=600)
        (out/'image-bank-build.log').write_text(built.stdout+built.stderr);built.check_returncode()
        run=subprocess.run([str(out/'image-bank-test')],text=True,capture_output=True,timeout=60,
            env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1:print_stacktrace=1'})
        (out/'image-bank-run.log').write_text(run.stdout+run.stderr);run.check_returncode();print(run.stdout,end='')
        if args.negative_controls or args.control:
            controls=[('early-retirement','renderer.cpp','    if(!C3D_FrameBegin(C3D_FRAME_NONBLOCK))','    collect();\n    if(!C3D_FrameBegin(C3D_FRAME_NONBLOCK))'),
                      ('stale-generation','renderer.hpp','++s.generation;','(void)0;'),
                      ('clear-reordering','renderer.cpp','    if(emitted)C3D_FrameSplit(GX_CMDLIST_FLUSH);\n    C3D_RenderTargetClear(activeTarget','    (void)emitted;\n    C3D_RenderTargetClear(activeTarget'),
                      ('projective-owned-mutation','renderer.cpp','            samplerViews[n]=view;sampler=&samplerViews[n];','            *sampler=view;'),
                      ('missing-material-parameters','renderer.cpp','    if((u.material.suppliedMask&p.parameterMask)!=p.parameterMask)return fail(Error::invalidAsset);','    (void)p.parameterMask;'),
                      ('parameter-channel-alias','contracts.hpp','channel=source%4;','channel=source/4%4;'),
                      ('sampler-resident-levels','renderer.cpp','        if(!prepared&&(u.samplerMask&(1u<<n))&&!validateSampler(u.samplers[n],bound[n]->maxLevel+1))return fail(Error::invalidAsset);','        (void)n;'),
                      ('model-parameter-preflight','model.cpp','        if(u.samplerMask||!validateUniforms(u,uniformBones[n])||(u.material.suppliedMask&uniformParameters[n])!=uniformParameters[n])return reject(Error::invalidAsset);','        (void)u;'),
                      ('scene-preflight','scene.cpp','        if(error!=Error::none)return {0,error};','        (void)error;'),
                      ('scene-tie-order','scene.cpp','        return a<b;','        return a>b;'),
                      ('scene-partial-result','scene.cpp','return {submitted,item.model->error()};','return {unsigned(items.size()),Error::none};'),
                      ('game-owned-shapes','game_draw.cpp','vacant->shapes[n]=std::uint16_t(shapes[n]);','vacant->shapes[n]=0;'),
                      ('game-stale-before-producer','game_draw.cpp','||model.revision!=binding->revision)return reject(Error::invalidHandle);\n    std::array<unsigned,maxShapeParts> selection;',')return reject(Error::invalidHandle);\n    std::array<unsigned,maxShapeParts> selection;'),
                      ('game-ignore-reentry','game_draw.cpp','if(submitting){invalidated=true;return reject(Error::protocol);}\n    if(!renderer)','if(submitting)return reject(Error::protocol);\n    if(!renderer)'),
                      ('game-partial-success','game_draw.cpp','    if(!result)refusal=model.refusal;\n    return result;','    if(!result)refusal=model.refusal;\n    return {count,Error::none};'),
                      ('game-source-dispatch','native_game_packet_fixture.hpp','            coloured(*packet);','        (void)packet;'),
                      ('solid-shape-state','native_game_packet_fixture.hpp','        dusk::pica::game::setShapePixel(dusk::pica::ownPixels);','        (void)0;'),
                      ('game-source-state-handoff','native_game_packet_fixture.hpp','        duskNativeGameDrawEnd();','    (void)0;'),
                      ('unseen-caster','game_draw.cpp','    return none&&!casting;','    return none;'),
                      ('unseen-carrier','game_draw.cpp','    if(count){hidden={};none=false;}','    if(count)none=false;'),
                      ('unseen-other-slots','game_draw.cpp','for(unsigned i=n;repeats&&i>used[s-1];--i)repeats=inputs[i].repeats;','repeats=repeats&&inputs[n].repeats;'),
                      ('unseen-empty-record','game_draw.cpp','if(hidden&&hidden->has(place))continue;\n        if(count==maxQueuedParts)break;','if(count==maxQueuedParts)break;\n        if(hidden&&hidden->has(place))continue;'),
                      ('plain-hidden','game_draw.cpp','if(hidden.has(place))continue;','(void)hidden;'),
                      ('plain-other-slots','game_draw.cpp','for(unsigned i=n;repeat&&i>used[s-1];--i)repeat=binding->inputs[i].repeats;','repeat=repeat&&binding->inputs[n].repeats;'),
                      ('plain-copies','game_draw.cpp','pixelOverride,opacity,eyePattern,std::uint8_t(others.size())};','pixelOverride,opacity,eyePattern,0};'),
                      ('plain-caster','game_draw.cpp','std::uint8_t(slots),std::uint8_t(depthOnlyPixels(pixelOverride)?0:casterSlot)','std::uint8_t(slots),casterSlot'),
                      ('plain-order','game_draw.cpp','for(;part!=end&&binding->shapes[*part]==shape;++part,++place){\n        if(hidden.has(place))continue;\n        const unsigned n=*part,slot=model.sequence[n].uniform;\n        unsigned at=0;while(at<slots&&used[at]<slot)++at;','for(;part!=end&&binding->shapes[*part]==shape;++part,++place){\n        if(hidden.has(place))continue;\n        const unsigned n=*part,slot=model.sequence[n].uniform;\n        unsigned at=0;while(at<slots&&used[at]!=slot)++at;'),
                      ('unseen-own-space','native_game_source_fixture.hpp','    base = *view;','    base = nullptr;'),
                      ('unseen-one-eye','game_draw.cpp','dusk::native::stereo::frameActive()?unseen::Sides(','false?unseen::Sides('),
                      ('copy-own-readers','game_draw.cpp','copyReads[std::min<std::size_t>(copiesAsked++,copyReads.size()-1)]','copyReads[0]'),
                      ('copy-first-reader','game_draw.cpp','if(copyWanted&&!local){','if(false){'),
                      ('copy-second-record','game_draw.cpp','takeLeftOut();cursor=from;more=true;','takeLeftOut();cursor=0*from;more=true;'),
                      ('copy-menu-readers','game_draw.cpp','pendingPicture=~0u;lastCopy=nullptr;','pendingPicture=~0u;'),
                      ('copy-short-edge','snapshot_layout.hpp','constexpr float edge=16;','constexpr float edge=15;'),
                      ('copy-edge-filter','snapshot_layout.hpp','(size+edge)*scale+.5f','(size+edge)*scale'),
                      ('copy-size-first','snapshot_layout.hpp','constexpr Size wanted=Size::half;','constexpr Size wanted=Size::lcd;'),
                      ('copy-size-filter','renderer.cpp','snapshot::drawn.x<snapshot::scaleX?Filter::linear:Filter::nearest','Filter::nearest'),
                      ('copy-size-crest','renderer.cpp','20.f/1024*snapshot::drawn.x/','20.f/1024*snapshot::scaleX/'),
                      ('copy-size-second','game_draw.cpp','snapshot::wanted!=snapshot::Size::lcd&&lastCopy==copyReads.data()&&','snapshot::wanted!=snapshot::Size::lcd&&'),
                      ('source-extent','game_source.cpp','if(declared!=original.size())return false;','(void)declared;'),
                      ('asset-source-identity','asset_pack.cpp','std::memcmp(b.data()+24,expected.sha256.data(),32)','false'),
                      ('asset-input-admission','game_assets.cpp','const auto bindings=pack.plan.bindings(inputs);','const auto bindings=pack.plan.bindings(63);'),
                      ('asset-shape-ownership','game_assets.cpp','std::copy_n(pack.shapes.data(),asset->partCount,asset->shapes);','std::fill_n(asset->shapes,asset->partCount,0u);'),
                      ('asset-shared-lifetime','game_assets.cpp','if(!asset->references){','if(asset->references<=1){'),
                      ('asset-environment-alias','game_assets.cpp','||!sameEnvironment(*asset)',''),
                      ('asset-external-context','game_assets.cpp','if(pack.requiresTextureContext)return fail(GameAssetError::textureContext);','(void)pack.requiresTextureContext;'),
                      ('model-values-kept','native_game_source_fixture.hpp','if (keepValues) j3dNativeValues.keep(j3dSys.getModel(), matPacket);','(void)keepValues;'),
                      ('model-values-shared','native_game_packet_fixture.hpp','            j3dNativeValues.share(packet.getModel()->getMatPacket(material), model->getMatPacket(material));','            (void)material;'),
                      ('dissolve-in-the-pass','native_game_packet_fixture.hpp','        DissolveScope dissolve(model, *packet.getShape());','        (void)packet;'),
                      ('dissolve-moves-the-image','renderer.cpp','*read=std::uint16_t(*read+(spare<<(4*k)));','(void)read;'),
                      ('shine-bias','vertex_warp.hpp','(image.value[c] - (e.bias & (1u << c) ? 128.f : 0.f))','image.value[c]'),
                      ('shine-far-apart','native_game_source_fixture.hpp','if (!(std::max(move.stray[0], move.stray[1]) <= 0.35f)) return refuse(WarpRefusal::source);','(void)0;'),
                      ('shine-each-draw','native_game_source_fixture.hpp','if (one.texels == image.texels.data() && one.model == model) return one.mean;','(void)one;'),
                      ('shine-other-model','native_game_source_fixture.hpp','one.texels == image.texels.data() && one.model == model','one.texels == image.texels.data()'),
                      ('shine-first-unit','native_game_source_fixture.hpp','const bool whole = !firstUnit && dusk','const bool whole = dusk'),
                      ('source-single-matrix-mode','native_game_source_fixture.hpp','mModelData->checkFlag(0x100) ||','false ||'),
                      ('model-resource-sharing','model.hpp','        for(unsigned n=0;n<count;++n)if(resources[n].id==id)return int(n);','        (void)resources;'),
                      ('model-partial-result','model.cpp','if(!submitPart(n,parameters[sequence[n].uniform]))return reject(failure,submitted);','if(!submitPart(n,parameters[sequence[n].uniform]))return {partCount,Error::none};'),
                      ('buffer-other-kept','pica_direct.hpp','const unsigned end=std::max(used,k.bufferUsed);','const unsigned end=used;'),
                      ('buffer-moved-stream','renderer.cpp','applied.buffer!=v&&!applied.samples&&!stream','applied.buffer!=v&&!stream'),
                      ('rows-last-word','pica_direct.hpp','for(unsigned n=from>>5;n<3;++n)if(const u32 left','for(unsigned n=from>>5;n<2;++n)if(const u32 left'),
                      ('units-named','renderer.cpp','applied.unitsRead[n]=std::uint8_t(unitsOf(env));','applied.unitsRead[n]|=std::uint8_t(unitsOf(env));'),
                      ('texels-kept','pica_direct.hpp','    if(!add(s,reg::texUnitConfig,1u<<16,0x4))return false;\n',''),
                      ('video-unit-1','renderer.cpp','if(n==1&&t->payload.other&&!unitReadsVideo(n,t->payload.value.fmt))','if(false)'),
                      ('video-painted','renderer.cpp','s.payload={tex,size,nullptr,immutable?Copy::undrawn:Copy::never};','s.payload={tex,size,nullptr,Copy::undrawn};(void)immutable;'),
                      ('video-two-eyes','renderer.cpp','if(two&&loan.usedBytes())for(auto& s:textures)','if(false)for(auto& s:textures)'),
                      ('video-loan-taken','renderer.cpp','twoEyes?nullptr:loan.take(t.bytes)','loan.take(t.bytes)'),
                      ('loan-overlap','video_images.hpp','++next)at=aligned(next->at+next->bytes);','++next)at=aligned(next->at+16);'),
                      ('index-spilled','instance_hints.hpp','        spilled[at.set>>5]|=1u<<(at.set&31);\n',''),
                      ('index-live-place','instance_hints.hpp','if(!v||v==mine||left(active,v,at.set,id))','if(((void)id,(void)active,true))'),
                      ('index-left-behind','instance_hints.hpp','        if(!now)return true;\n        const auto at=place(now);\n        return at.set!=set||at.tag!=v>>slotBits;\n','        (void)now;(void)set;return false;\n'),
                      ('lines-refusal','game_draw.cpp','                if(quietly(refusedDraw(result.error)))return again;\n                // The first point','                // The first point'),
                      ('lines-size','game_draw.cpp','if(!linestrips::valid(frame)||bytes!=sizeof strips+sizeof(FlatUniforms)+linestrips::pointBytes(frame))','if(!linestrips::valid(frame))'),
                      ('lines-one-short','lines.hpp','return 6u * f.lines * (f.points - 1u);','return 6u * f.lines * (f.points - 1u) - 6u;'),
                      ('video-rest','renderer.cpp','std::uint32_t(stats.frames)-t.drawn>=copyRest','true'),
                      ('video-never-rests','renderer.cpp','else if(++refusedPictures>=copySearch){','else if(false){'),
                      ('mesh-kept','renderer.cpp','dropParts(slot);meshUse[slot]={};','(void)slot;meshUse[slot]={};'),
                      ('mesh-use-kept','renderer.cpp','dropParts(slot);meshUse[slot]={};','dropParts(slot);'),
                      ('mesh-own-list','renderer.cpp','    indices=seenByPica(indices);\n',''),
                      ('mesh-part','renderer.hpp','-drawnMesh.from-(part?drawnMesh.end[part-1]:0);','-drawnMesh.from;'),
                      ('mesh-levels-part','renderer.cpp','    if(part==MeshPart::levels)return {zero_uv::levelOffset(info),info.levelBytes};\n','    if(part==MeshPart::levels)return {zero_uv::levelOffset(info),0};\n'),
                      ('mesh-levels-uncounted','renderer.cpp','if(const unsigned part=drawnPart(indices);part<meshParts)use->drawn[part]+=count;','if(drawnPart(indices)<meshParts)++use->drawn[1];'),
                      ('mesh-worth','mesh_choice.hpp','        if(a.worth!=b.worth)return a.worth>b.worth;\n',''),
                      ('mesh-turns','mesh_choice.hpp','(placed?1.125f:1.f)','(placed?1.f:1.f)'),
                      ('mesh-idle','mesh_choice.hpp','&&!smoothed[2]&&!copies;}','&&!smoothed[2];}'),
                      ('mesh-gaps','renderer.cpp','const bool again=meshGaps&&!(++meshChoices&7);','const bool again=false;'),
                      ('mesh-wanted-dropped','renderer.cpp','if(!p.placed||p.wanted)continue;\n        p.placed=false;','if(!p.placed)continue;\n        p.placed=false;'),
                      ('mesh-lost-turn','renderer.cpp','{meshPlace.give(copy);return;} // Again in the next picture.','{meshPlace.give(copy);continue;}'),
                      ('caster-small','renderer.cpp','            for(auto& row:rows)for(float& x:row)x=settled(x);\n',''),
                      ('caster-lost-all','renderer.cpp','lostTiles|=1u<<(part.slot-1);','lostTiles=~0u;'),
                      ('caster-lost-twice','renderer.cpp','            if(part.slot<=32&&(lostTiles>>(part.slot-1)&1))continue;\n','            (void)lostTiles;\n'),
                      ('caster-old-tile','renderer.cpp','            if(!validRow(rows[0])||!validRow(rows[1])){','            if(false){'),
                      ('caster-unchecked','renderer.cpp','        if(casterSlot&&!validPalette(u.palette))return fail(Error::invalidAsset);\n',''),
                      ('shadow-refusal','game_draw.cpp','            if(quietly(refusedDraw(drawnError)))return again;\n            std::snprintf(queuedFailureText,sizeof queuedFailureText,"Native shadow','            std::snprintf(queuedFailureText,sizeof queuedFailureText,"Native shadow'),
                      ('copy-refusal','game_draw.cpp','            if(quietly(refusedDraw(drawnError)))return again;\n            std::snprintf(queuedFailureText,sizeof queuedFailureText,"Native snapshot','            std::snprintf(queuedFailureText,sizeof queuedFailureText,"Native snapshot'),
                      ('small-left-out','game_draw.cpp','if(!sound||(sound==all&&!small))return result;','(void)small;if(!sound||sound==all)return result;'),
                      ('small-named','game_draw.cpp','    if(sound!=all)game::mendedShape();','    game::mendedShape();'),
                      ('small-phase','contracts.cpp','each(u.ambient);one(u.motionPhase);','each(u.ambient);'),
                      ('small-normals','contracts.cpp','for(unsigned i=0;i<3*u.palette.count;++i)each(u.palette.normal[i]);','(void)separateNormals;'),
                      ('video-kept','renderer.cpp','stats.textureBytes-=s.payload.bytes;dropCopy(s.payload);if(!s.borrowed)','stats.textureBytes-=s.payload.bytes;if(!s.borrowed)')]
            if unknown:=set(args.control)-{c[0] for c in controls}:raise RuntimeError('No such control: '+', '.join(sorted(unknown)))
            if args.control:controls=[c for c in controls if c[0] in args.control]
            # The renderer's own words (pica_direct.hpp) go out only with direct commands.
            direct_state={'buffer-other-kept','buffer-moved-stream','rows-last-word','units-named'} # Seen in the registers of its draws.
            direct_only={'texels-kept',*direct_state}
            # The half texel of the filter shows at the disc's size alone, which the diagnostic build has. Its main takes no files.
            diagnostic_only={'copy-edge-filter'}
            if not (out/'extern').exists():(out/'extern').symlink_to(ROOT/'Source/extern') # lines.hpp's own "../../../extern/"
            def plant(control):
                name,file,old,new=control
                variant=out/'mutants'/name;directory=variant/'native';directory.mkdir(parents=True,exist_ok=True)
                if not (variant/'runtime').exists():(variant/'runtime').symlink_to(native/'runtime') # the headers' own "../runtime/"
                for p in (native/'native').glob('*'):
                    if p.suffix in ('.hpp','.cpp','.inc'):shutil.copy2(p,directory/p.name)
                shutil.copy2(out/'native_game_packet_fixture.hpp',directory/'native_game_packet_fixture.hpp')
                shutil.copy2(out/'native_game_source_fixture.hpp',directory/'native_game_source_fixture.hpp')
                path=directory/file;text=path.read_text();assert text.count(old)==1,name;path.write_text(text.replace(old,new))
                variant_command=(diagnostic if name in diagnostic_only else command).copy();variant_command.insert(1,'-I'+str(variant))
                variant_command.insert(2,'-I'+str(directory))
                for i,arg in enumerate(variant_command):
                    if arg in map(str,sources[:-1]) and Path(arg).parent==native/'native':variant_command[i]=str(directory/Path(arg).name)
                variant_command[-1]=str(variant/'test')
                # The asset cases damage and repair their files: one stopped halfway would make every later control fail there.
                assets=variant/'asset-fixture';shutil.rmtree(assets,ignore_errors=True);shutil.copytree(asset_dir,assets)
                # A fault in one .cpp leaves the other units as they were built.
                whole=out/('diagnostic-units' if name in diagnostic_only else 'units') if file.endswith('.cpp') else None
                built=compile_units(variant_command,variant/'units',2,whole,file)
                (variant/'build.log').write_text(built.stdout+built.stderr);built.check_returncode()
                inputs=[] if name in diagnostic_only else [str(f) for f in (fixture_path,texture_path,material_path,source_material_path,buffered_path,pose_path,assets)]
                result=subprocess.run([str(variant/'test'),*inputs],text=True,capture_output=True,timeout=60,
                    env={**os.environ,'ASAN_OPTIONS':'halt_on_error=1:abort_on_error=1','UBSAN_OPTIONS':'halt_on_error=1',
                         **({'DUSK_DIRECT':'1','DUSK_DIRECT_LOG':str(variant/'direct.log')} if name in direct_only else {})})
                (variant/'run.log').write_text(result.stdout+result.stderr)
                differs=name in direct_state and result.returncode==0 and (variant/'direct.log').read_text().splitlines()[2:]!=direct[2:]
                assert result.returncode!=0 or differs,'Undetected mutation '+name
                return {'name':name,'exit':result.returncode,'detected':True}
            with ThreadPoolExecutor(4) as pool:receipt['negative_controls']=list(pool.map(plant,controls))
            print(f"PASS {len(controls)} planted faults found: "+', '.join(c[0] for c in controls))
        assert before=={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},'Inputs changed during verification'
        receipt['status']='pass'
    except (OSError,subprocess.SubprocessError,AssertionError) as error:
        receipt.update(status='fail',error=str(error));raise
    finally:
        receipt['source_sha256']=before
        (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')

if __name__=='__main__':main()
