#pragma once
// A model ready for the PICA (COOKED_MODEL_FORMAT.md): the tables Model keeps
// and the bytes the GPU reads, as the Mac's run of the same code left them
// (Tools/3ds/cook_models.cpp). From a .dna pack the console makes them itself
// at every load: 463 ms of a 5.55 MB room's 577 after its bytes were read.
//
// CPU part: one malloc'd block, a header and tables in place. What only the
// adoption reads lies at the end, so the block then shrinks to `resident`.
// GPU part: one block of linear memory, images first, then meshes.
// Neither holds a pointer: a mesh or an image names its offset in the GPU part.
#include "deform_map.hpp"
#include "game_source.hpp"
#include "mesh_visibility.hpp"
#include "pack.hpp"
#include <bit>
#include <cstring>

namespace dusk::pica::cooked {
inline constexpr std::uint32_t magic=0x4d434c44; // "DLCM"
// Raise with any change below, or to a type below. The console takes this
// number only, so models of another one are never read with these tables.
inline constexpr std::uint32_t version=5;
inline constexpr std::uint32_t imageAlignment=128,meshAlignment=16;
inline constexpr unsigned maxImages=64;

struct Header {
    std::uint32_t magic{},version{},cpuBytes{},gpuBytes{},boxes{};
    std::uint32_t deformBytes{}; // 0: the game does not move its vertices.
    std::uint16_t parts{},slots{},meshes{},materials{},images{};
    std::uint8_t inputs{}; // ModelInput bits its producer must supply.
    std::uint8_t facePatterns{};
    bool needsDepth{};
    std::uint8_t patternUnits{};   // Texture patterns (pattern_map.hpp),
    std::uint16_t patternChoices{}; // 0 for a model none of them reaches.
    SourceIdentity source{};
};
// A resource's number in the source pack, and the renderer's handle (0 here).
template<class H> struct Resource {std::uint32_t id{};H handle{};};
struct Part {
    std::uint16_t mesh{},material{},uniform{};std::uint8_t textureMask{};
    std::array<std::uint8_t,3> images{255,255,255};std::array<Sampler,3> samplers{};
    std::uint8_t highestBone{},parameters{};bool depth{},perDrawFog{},fogOverlay{};
    std::uint8_t solid{}; // Model::solidAlpha of its material.
    std::uint8_t pattern{},zero{}; // Its place in the pattern units + 1; 0: no texture pattern reaches it.
    bool operator==(const Part&)const=default;
};
// The texture unit of a program that follows a texture pattern, and the
// image and the sampler of each texture number that one can bring.
struct PatternUnit {
    std::uint16_t first{},count{};std::uint8_t unit{},zero{};
    bool operator==(const PatternUnit&)const=default;
};
struct PatternChoice {
    std::uint8_t number{},image{};Sampler sampler{};
    bool operator==(const PatternChoice&)const=default;
};

// Read once, at the adoption.
struct Mesh {
    std::uint32_t offset{},vertices{};
    std::uint16_t indices{},motionWidth{};
    std::uint8_t highestBone{};
    bool rigidFirst{},fine{},deformed{};
    std::array<float,4> sphere{0,0,0,-1}; // Negative radius: no boxes.
    std::uint32_t levelBytes{}; // The run of level_map.hpp after its triangles; 0: none.
};
struct Image {
    std::uint32_t offset{};
    std::uint16_t width{},height{};
    TextureFormat format{};
    std::uint8_t levels{},zero[2]{};
};
// A Material up to its baked fog table, which a model drawn with the game's
// live fog never has. Renderer::createMaterial's own code makes the combiner
// words from it: they are Citro3D's, whose types the Mac's stubs do not share.
using MaterialState=std::array<std::byte,offsetof(Material,fogValues)>;

// The console reads these as the Mac wrote them.
static_assert(std::endian::native==std::endian::little);
static_assert(sizeof(Header)==76&&offsetof(Header,parts)==24&&offsetof(Header,inputs)==34&&offsetof(Header,needsDepth)==36&&offsetof(Header,patternChoices)==38&&offsetof(Header,source)==40);
static_assert(sizeof(Mesh)==36&&offsetof(Mesh,indices)==8&&offsetof(Mesh,highestBone)==12&&offsetof(Mesh,deformed)==15&&offsetof(Mesh,sphere)==16&&offsetof(Mesh,levelBytes)==32);
static_assert(sizeof(Image)==12&&offsetof(Image,format)==8&&offsetof(Image,levels)==9);
static_assert(sizeof(Sampler)==10&&offsetof(Sampler,magnify)==2&&offsetof(Sampler,firstLevel)==5&&offsetof(Sampler,lodBias)==8);
static_assert(sizeof(Part)==48&&offsetof(Part,textureMask)==6&&offsetof(Part,images)==7&&offsetof(Part,samplers)==10&&
              offsetof(Part,highestBone)==40&&offsetof(Part,depth)==42&&offsetof(Part,fogOverlay)==44&&offsetof(Part,solid)==45&&offsetof(Part,pattern)==46);
static_assert(sizeof(PatternUnit)==6&&offsetof(PatternUnit,unit)==4&&sizeof(PatternChoice)==12&&offsetof(PatternChoice,sampler)==2);
static_assert(sizeof(Resource<MeshHandle>)==8&&offsetof(Resource<MeshHandle>,handle)==4);
static_assert(sizeof(visibility::Box)==24&&offsetof(visibility::Box,hi)==12);
static_assert(sizeof(UniformBinding)==56&&offsetof(UniformBinding,palette)==12&&sizeof(UniformBinding{}.palette[0])==2&&offsetof(UniformBinding,coordinates)==44&&offsetof(UniformBinding,parameterColors)==47&&
              offsetof(UniformBinding,parameterSigned)==48&&offsetof(UniformBinding,mapped)==49&&offsetof(UniformBinding,sceneInputs)==50&&offsetof(UniformBinding,pass)==51&&offsetof(UniformBinding,pattern)==54);
static_assert(sizeof(Stage)==28&&offsetof(Stage,rgbOperand)==6&&offsetof(Stage,rgbFunction)==12&&offsetof(Stage,constant)==16&&offsetof(Stage,constantBindings)==20&&offsetof(Stage,rgbScale)==24);
static_assert(offsetof(Material,stageCount)==168&&offsetof(Material,textureMask)==172&&offsetof(Material,blend)==176&&offsetof(Material,customBlend)==177&&
              offsetof(Material,cull)==183&&offsetof(Material,depth)==184&&offsetof(Material,alpha)==185&&offsetof(Material,depthTest)==186&&
              offsetof(Material,alphaReference)==190&&offsetof(Material,bufferAlphaMask)==192&&offsetof(Material,bufferColor)==196&&offsetof(Material,perDrawFog)==200&&
              offsetof(Material,fogAfter)==201&&offsetof(Material,fogBlack)==202&&offsetof(Material,laterPass)==203&&offsetof(Material,alphaTestDepthOnly)==204&&
              offsetof(Material,route)==205&&offsetof(Material,fog)==206&&offsetof(Material,fogDepthFlip)==207&&
              offsetof(Material,fogColor)==208&&sizeof(MaterialState)==212);
// Each flag of a UniformBinding is the bit both compilers put it in.
constexpr bool flagsInPlace(){
    const auto stored=[](unsigned at,std::uint8_t value){
        std::array<std::uint8_t,sizeof(UniformBinding)> bytes{};bytes[at]=value;
        return std::bit_cast<UniformBinding>(bytes);
    };
    return stored(52,1).independentNormals&&stored(52,2).motionCode==1&&stored(52,8).motionCode==4&&stored(52,16).phaseAtlas&&
        stored(52,32).vertexColor&&stored(52,64).warpScale7&&stored(52,128).sceneSnapshot&&
        stored(53,1).depthSnapshot&&stored(53,2).axialNormals&&stored(53,4).repeats&&stored(53,8).posedNormals;
}
#if !defined(__clang__) // Clang cannot cast bit-fields in a constant: the cooker asks when it starts.
static_assert(flagsInPlace());
#endif

inline GeometryInfo geometry(const Mesh& m){
    GeometryInfo g;g.highestBone=m.highestBone;g.vertices=m.vertices;g.indices=m.indices;g.rigidFirst=m.rigidFirst;g.deformed=m.deformed;g.motionWidth=m.motionWidth;g.levelBytes=m.levelBytes;
    g.bytes=align16(std::size_t(m.vertices)*sizeof(Vertex))+align16(std::size_t(m.indices)*2)+align16(std::size_t(m.vertices)*4)*motionPhases(m.motionWidth)+m.levelBytes;
    return g;
}
inline TextureInfo texture(const Image& i){
    TextureInfo t{i.width,i.height,i.format};t.mipLevels=i.levels;
    return t;
}
inline void restore(const MaterialState& from,Material& to){std::memcpy(static_cast<void*>(&to),from.data(),sizeof from);}
// A mesh's boxes: one per 96 indices, then (fine) one per 24.
inline unsigned boxesOf(const Mesh& m){
    return m.sphere[3]<0?0:visibility::count(m.indices)+(m.fine?visibility::fineCount(m.indices):0);
}

// The map's row for a mesh; no vertices: it has none.
inline DeformMap::Mesh rowOf(const DeformMap& map,std::uint32_t mesh){
    for(unsigned n=0;n<map.size();++n)if(const auto row=map.mesh(n);row.id==mesh)return row;
    return {};
}

// Where each table of the CPU part starts: the counts alone say it.
struct Layout {
    std::uint32_t uniforms,shapes,meshes,materials,images,boxes,parts,patternUnits,patternChoices,flags,resident,meshRecords,imageRecords,materialStates,deform,end;
    explicit constexpr Layout(const Header& h):
        uniforms(sizeof(Header)),
        shapes(uniforms+h.slots*sizeof(UniformBinding)),
        meshes(shapes+h.parts*sizeof(unsigned)),
        materials(meshes+h.meshes*sizeof(Resource<MeshHandle>)),
        images(materials+h.materials*sizeof(Resource<MaterialHandle>)),
        boxes(images+h.images*sizeof(Resource<TextureHandle>)),
        parts(boxes+h.boxes*sizeof(visibility::Box)),
        patternUnits(parts+h.parts*sizeof(Part)),
        patternChoices(patternUnits+h.patternUnits*sizeof(PatternUnit)),
        flags(patternChoices+h.patternChoices*sizeof(PatternChoice)),
        resident((flags+h.slots*5u+3u)&~3u),
        meshRecords(resident),
        imageRecords(meshRecords+h.meshes*sizeof(Mesh)),
        materialStates(imageRecords+h.images*sizeof(Image)),
        deform(materialStates+h.materials*sizeof(MaterialState)),
        end(deform+h.deformBytes){}
};
static_assert(sizeof(Header)%4==0&&sizeof(UniformBinding)%4==0&&sizeof(visibility::Box)%4==0&&sizeof(Mesh)%4==0&&sizeof(Image)%4==0&&
              sizeof(MaterialState)%4==0&&alignof(UniformBinding)==4&&alignof(visibility::Box)==4&&alignof(Part)==2&&alignof(PatternUnit)==2&&alignof(PatternChoice)==2);

// The tables a model keeps, in its block.
struct Tables {
    std::span<UniformBinding> uniforms;
    std::span<unsigned> shapes; // One source shape per part.
    std::span<Resource<MeshHandle>> meshes;
    std::span<Resource<MaterialHandle>> materials;
    std::span<Resource<TextureHandle>> images;
    std::span<visibility::Box> boxes;
    std::span<Part> parts;
    std::span<PatternUnit> patternUnits;
    std::span<PatternChoice> patternChoices;
    std::span<std::uint8_t> motionCode,uniformBones,uniformParameters,uniformTextures; // By uniform slot.
    std::span<bool> uniformUsed;
    Tables()=default;
    explicit Tables(std::byte* block){
        const auto& h=*reinterpret_cast<const Header*>(block);
        const Layout at(h);
        const auto place=[&]<class T>(std::span<T>& table,std::uint32_t offset,std::size_t count){table={reinterpret_cast<T*>(block+offset),count};};
        place(uniforms,at.uniforms,h.slots);place(shapes,at.shapes,h.parts);
        place(meshes,at.meshes,h.meshes);place(materials,at.materials,h.materials);place(images,at.images,h.images);
        place(boxes,at.boxes,h.boxes);place(parts,at.parts,h.parts);
        place(patternUnits,at.patternUnits,h.patternUnits);place(patternChoices,at.patternChoices,h.patternChoices);
        place(motionCode,at.flags,h.slots);place(uniformBones,at.flags+h.slots,h.slots);
        place(uniformParameters,at.flags+2u*h.slots,h.slots);place(uniformTextures,at.flags+3u*h.slots,h.slots);
        place(uniformUsed,at.flags+4u*h.slots,h.slots);
    }
};
// A whole CPU part.
struct Ready {
    std::byte* block{};
    std::uint32_t resident{};
    Tables tables;
    std::span<Mesh> meshes;
    std::span<Image> images;
    std::span<MaterialState> materials;
    std::span<std::byte> deform; // The pack's own map (DEFORM_MAP_FORMAT.md).
    DeformMap map;               // Set by open().
    const Header& header()const{return *reinterpret_cast<const Header*>(block);}
    Ready()=default;
    explicit Ready(std::byte* bytes):block(bytes),tables(bytes){
        const auto& h=header();const Layout at(h);resident=at.resident;
        meshes={reinterpret_cast<Mesh*>(bytes+at.meshRecords),h.meshes};
        images={reinterpret_cast<Image*>(bytes+at.imageRecords),h.images};
        materials={reinterpret_cast<MaterialState*>(bytes+at.materialStates),h.materials};
        deform={bytes+at.deform,h.deformBytes};
    }
};
// What a ready model asks for before its GPU part is read: this much linear
// memory, aligned to imageAlignment, and none after that. From its CPU part;
// 0: not a ready model of this version.
inline std::uint32_t linearBytes(std::span<const std::byte> cpu){
    Header h;
    if(cpu.size()<sizeof h)return 0;
    std::memcpy(static_cast<void*>(&h),cpu.data(),sizeof h);
    return h.magic==magic&&h.version==version?h.gpuBytes:0;
}
// False: not this model, not this version, or a number that would send a
// table read or the PICA outside the two parts. The file's sums already
// covered the bytes, so this looks at no vertex, index or texel.
inline bool open(std::byte* block,std::size_t cpuBytes,std::size_t gpuBytes,const SourceIdentity& source,Ready& out){
    out={};
    if(!block||cpuBytes<sizeof(Header))return false;
    const auto& h=*reinterpret_cast<const Header*>(block);
    if(h.magic!=magic||h.version!=version||h.cpuBytes!=cpuBytes||h.gpuBytes!=gpuBytes||h.source!=source)return false;
    if(!h.parts||h.parts>maxModelParts||!h.slots||h.slots>maxModelParts||!h.meshes||h.meshes>h.parts||!h.materials||h.materials>h.parts||
       h.images>maxImages||h.facePatterns>h.images||h.boxes>cpuBytes/sizeof(visibility::Box)||
       h.deformBytes>cpuBytes||Layout(h).end!=cpuBytes)return false;
    Ready ready(block);
    if(h.deformBytes&&(DeformMap::open(ready.deform,ready.map,true)!=PackError::none||ready.map.size()!=h.meshes))return false;
    const auto inside=[&](std::uint32_t offset,std::uint32_t alignment,std::size_t bytes){
        return offset%alignment==0&&bytes&&offset<=gpuBytes&&bytes<=gpuBytes-offset;
    };
    for(const auto& i:ready.images)if(!inside(i.offset,imageAlignment,textureBytes(texture(i))))return false;
    std::size_t boxes=0;
    for(unsigned n=0;n<h.meshes;++n){
        const auto& m=ready.meshes[n];
        if(!m.vertices||m.vertices>65536||!m.indices||m.indices%3||(m.motionWidth&&(m.motionWidth<32||m.motionWidth>256||!std::has_single_bit(m.motionWidth)))||
           m.levelBytes%16||(m.motionWidth&&m.levelBytes)||!inside(m.offset,meshAlignment,geometry(m).bytes)||m.deformed!=(ready.map.size()!=0))return false;
        if(m.deformed&&(m.motionWidth||rowOf(ready.map,ready.tables.meshes[n].id).vertices!=m.vertices))return false;
        boxes+=boxesOf(m);
    }
    if(boxes!=h.boxes)return false;
    for(const auto& u:ready.tables.patternUnits)if(u.unit>2||!u.count||u.first+u.count>h.patternChoices)return false;
    for(const auto& c:ready.tables.patternChoices)if(c.image>=h.images||!validateSampler(c.sampler,ready.images[c.image].levels))return false;
    for(const auto& p:ready.tables.parts){
        if(p.mesh>=h.meshes||p.material>=h.materials||p.uniform>=h.slots||p.pattern>h.patternUnits||
           (p.pattern&&p.images[ready.tables.patternUnits[p.pattern-1].unit]==255))return false;
        for(unsigned unit=0;unit<3;++unit){
            const auto n=p.images[unit];
            if((n!=255&&n>=h.images)||!validateSampler(p.samplers[unit],n==255?8:ready.images[n].levels))return false;
        }
    }
    Material state;
    for(const auto& m:ready.materials){
        restore(m,state);
        if(state.fog||!validateMaterial(state))return false;
    }
    out=ready;return true;
}
}
