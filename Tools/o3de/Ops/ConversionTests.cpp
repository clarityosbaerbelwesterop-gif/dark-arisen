#include "ArtKitArchipelago.h"
#include "ArtKitCore.h"
#include "ArtKitHumans.h"
#include "Gltf.h"
#include "Hash.h"
#include "Json.h"
#include "O3deIds.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <map>
#include <set>
#include <string>
#include <vector>

using namespace DarkArisen::Tools;
namespace fs = std::filesystem;

namespace
{
    int Failures = 0;

    void Check(const bool Condition, const char* What)
    {
        if (!Condition)
        {
            ++Failures;
            std::cerr << "FAILED: " << What << "\n";
        }
    }

    std::string Read(const fs::path& Path)
    {
        std::ifstream Stream(Path, std::ios::binary);
        return std::string((std::istreambuf_iterator<char>(Stream)), std::istreambuf_iterator<char>());
    }

    /** How far a clip lifts the shoulder joint against the rib cage, lowest and highest over the clip (m). False if the clip does not say. */
    bool ShoulderLift(const std::string& Motion, const std::string& Side, double& Low, double& High)
    {
        JsonValue G;
        std::string Error;
        if (!JsonReader::Parse(Motion, G, Error)) return false;
        const std::string& Uri = G.Find("buffers")->Items[0].Find("uri")->Text;
        const std::size_t Comma = Uri.find(',');
        if (Comma == std::string::npos) return false;
        std::vector<std::uint8_t> Bytes;
        std::uint32_t Bits = 0;
        int Have = 0;
        for (std::size_t I = Comma + 1; I < Uri.size() && Uri[I] != '='; ++I)
        {
            const char C = Uri[I];
            const int V = C >= 'A' && C <= 'Z' ? C - 'A' : C >= 'a' && C <= 'z' ? C - 'a' + 26 : C >= '0' && C <= '9' ? C - '0' + 52 : C == '+' ? 62 : 63;
            Bits = (Bits << 6) | static_cast<std::uint32_t>(V);
            Have += 6;
            if (Have >= 8)
            {
                Have -= 8;
                Bytes.push_back(static_cast<std::uint8_t>((Bits >> Have) & 255));
            }
        }
        const auto& Nodes = G.Find("nodes")->Items;
        int Clavicle = -1;
        double Arm[3] = {0, 0, 0};
        for (std::size_t I = 0; I < Nodes.size(); ++I)
        {
            const std::string& Name = Nodes[I].Find("name")->Text;
            if (Name == "clavicle." + Side) Clavicle = static_cast<int>(I);
            if (Name == "shoulder01." + Side || Name == "upperarm01." + Side)
                for (std::size_t K = 0; K < 3; ++K) Arm[K] += Nodes[I].Find("translation")->Items[K].Number;
        }
        const JsonValue& Animation = G.Find("animations")->Items[0];
        for (const JsonValue& Channel : Animation.Find("channels")->Items)
        {
            const JsonValue* Target = Channel.Find("target");
            if (static_cast<int>(Target->Find("node")->Number) != Clavicle || Target->Find("path")->Text != "rotation") continue;
            const JsonValue& Sampler = Animation.Find("samplers")->Items[static_cast<std::size_t>(Channel.Find("sampler")->Number)];
            const JsonValue& Accessor = G.Find("accessors")->Items[static_cast<std::size_t>(Sampler.Find("output")->Number)];
            const JsonValue& View = G.Find("bufferViews")->Items[static_cast<std::size_t>(Accessor.Find("bufferView")->Number)];
            const std::size_t First = View.Find("byteOffset") ? static_cast<std::size_t>(View.Find("byteOffset")->Number) : 0;
            const auto Count = static_cast<std::size_t>(Accessor.Find("count")->Number);
            if (Count == 0 || First + Count * 16 > Bytes.size()) return false;
            Low = 1e9;
            High = -1e9;
            for (std::size_t K = 0; K < Count; ++K)
            {
                float Q[4];
                std::memcpy(Q, Bytes.data() + First + K * 16, 16);
                const double X = Q[0], Y = Q[1], Z = Q[2], W = Q[3];
                const double Up = 2 * (X * Y + Z * W) * Arm[0] + (1 - 2 * (X * X + Z * Z)) * Arm[1] + 2 * (Y * Z - X * W) * Arm[2] - Arm[1];
                Low = std::min(Low, Up);
                High = std::max(High, Up);
            }
            return true;
        }
        return false;
    }

    std::string Base64(const std::vector<std::uint8_t>& Bytes)
    {
        static constexpr char Alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        std::string Out;
        for (std::size_t Offset = 0; Offset < Bytes.size(); Offset += 3)
        {
            const std::size_t Remaining = Bytes.size() - Offset;
            std::uint32_t Triple = static_cast<std::uint32_t>(Bytes[Offset]) << 16;
            if (Remaining > 1) Triple |= static_cast<std::uint32_t>(Bytes[Offset + 1]) << 8;
            if (Remaining > 2) Triple |= Bytes[Offset + 2];
            Out += Alphabet[(Triple >> 18) & 63];
            Out += Alphabet[(Triple >> 12) & 63];
            Out += Remaining > 1 ? Alphabet[(Triple >> 6) & 63] : '=';
            Out += Remaining > 2 ? Alphabet[Triple & 63] : '=';
        }
        return Out;
    }

    std::vector<std::uint8_t> Unbase64(const std::string& Text)
    {
        std::vector<std::uint8_t> Out;
        std::uint32_t Accumulator = 0;
        int Bits = 0;
        for (const char Character : Text)
        {
            const char* Found = std::strchr("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/", Character);
            if (Character == '=' || !Found) break;
            Accumulator = (Accumulator << 6) | static_cast<std::uint32_t>(Found - "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/");
            Bits += 6;
            if (Bits >= 8)
            {
                Bits -= 8;
                Out.push_back(static_cast<std::uint8_t>((Accumulator >> Bits) & 0xFF));
            }
        }
        return Out;
    }

    /** One triangle, Z-up source frame: (0,0,0) (2,0,0) (0,1,3). */
    std::string TriangleGltf(const std::string& Extra = "")
    {
        std::vector<std::uint8_t> Bytes(3 * 12 + 6 + 2, 0);
        const float Points[9] = {0, 0, 0, 2, 0, 0, 0, 1, 3};
        std::memcpy(Bytes.data(), Points, sizeof(Points));
        const std::uint16_t Indices[3] = {0, 1, 2};
        std::memcpy(Bytes.data() + 36, Indices, sizeof(Indices));
        return R"({"asset":{"version":"2.0","generator":"test"},)" + Extra +
            R"("buffers":[{"byteLength":44,"uri":"data:application/octet-stream;base64,)" + Base64(Bytes) + R"("}],)"
            R"("bufferViews":[{"buffer":0,"byteOffset":0,"byteLength":36},{"buffer":0,"byteOffset":36,"byteLength":6}],)"
            R"("accessors":[{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3","min":[0,0,0],"max":[2,1,3]},)"
            R"({"bufferView":1,"componentType":5123,"count":3,"type":"SCALAR"}],)"
            R"("meshes":[{"primitives":[{"attributes":{"POSITION":0},"indices":1}]}],"nodes":[{"mesh":0}],"scenes":[{"nodes":[0]}],"scene":0})";
    }

    /** O3DE's AssImp import with AssImpReadRootTransform: glTF g -> (-g.x, g.z, g.y). */
    Vec3d O3deImport(const Vec3d& G) { return {-G.X, G.Z, G.Y}; }
}

int main()
{
    // Hash primitives: published test vectors.
    Check(ToHex(Sha1("abc").data(), 20) == "a9993e364706816aba3e25717850c26c9cd0d89d", "SHA1(abc)");
    Check(ToHex(Sha1("").data(), 20) == "da39a3ee5e6b4b0d3255bfef95601890afd80709", "SHA1(empty)");
    Check(ToHex(Sha1(std::string(1000, 'a')).data(), 20) == "291e9a6c66994949b57ba5e650361e98fc36b1ba", "SHA1 multi-block");
    Check(Crc32("123456789") == 0xCBF43926u, "CRC32 check value");
    Check(Crc32("ABC", true) == Crc32("abc"), "CRC32 lowercase folding");

    // O3DE identifiers, checked against a prefab committed in the pinned O3DE 2605.0 engine
    // (TestDependenciesLevel.prefab: groundplane_512x512m.fbx model).
    Check(SourceAssetUuid("Objects/Groudplane/groundplane_512x512m.fbx") == "{0CD745C0-6AA8-569A-A68A-73A3270986C4}",
        "source UUID matches the O3DE Asset Processor");
    Check(AtomModelSubId("groundplane_512x512m") == 277889906u, "Atom model sub-id matches the O3DE model builder");

    // JSON writer: deterministic, round-trips numbers exactly.
    JsonValue Parsed;
    std::string Error;
    Check(JsonReader::Parse(R"({"b":[1,0.1,-2.5e-7,12345678901234],"a":"q\"\\\n"})", Parsed, Error), "JSON parse for writer");
    const std::string Written = JsonWriter::Write(Parsed);
    Check(Written == R"({"a":"q\"\\\n","b":[1,0.1,-2.5e-07,12345678901234]})", "JSON writer is compact, ordered and exact");
    JsonValue Again;
    Check(JsonReader::Parse(JsonWriter::Write(Parsed, 2), Again, Error) && JsonWriter::Write(Again) == Written, "pretty JSON round-trips");

    // Frame: port (-Y in Unreal) stays on the left when facing +X in right-handed O3DE.
    const Vec3d Port = LayoutToWorld({100.0, -340.0, 220.0});
    Check(Port.X == 1.0 && Port.Y == 3.4 && Port.Z == 2.2, "layout anchors mirror Y into O3DE metres");

    // Greybox conversion of a synthetic triangle.
    std::string Converted;
    GltfConversionStats Stats;
    Check(ConvertGreyboxGltf(TriangleGltf(), Converted, Stats, Error), "triangle converts");
    Check(Stats.Vertices == 3 && Stats.Triangles == 1, "conversion stats");
    JsonValue Out;
    Check(JsonReader::Parse(Converted, Out, Error), "converted glTF is JSON");
    const std::string Uri = Out.Find("buffers")->Items[0].Find("uri")->Text;
    const std::vector<std::uint8_t> Bytes = Unbase64(Uri.substr(Uri.find(',') + 1));
    Check(Bytes.size() == 44, "buffer length preserved");
    float Points[9] = {};
    std::uint16_t Indices[3] = {};
    std::memcpy(Points, Bytes.data(), sizeof(Points));
    std::memcpy(Indices, Bytes.data() + 36, sizeof(Indices));
    const Vec3d Source[3] = {{0, 0, 0}, {2, 0, 0}, {0, 1, 3}};
    bool Placed = true;
    for (int Vertex = 0; Vertex < 3; ++Vertex)
    {
        const Vec3d World = O3deImport({Points[Vertex * 3], Points[Vertex * 3 + 1], Points[Vertex * 3 + 2]});
        Placed = Placed && World.X == Source[Vertex].X && World.Y == -Source[Vertex].Y && World.Z == Source[Vertex].Z;
    }
    Check(Placed, "O3DE import of the converted mesh lands on (x, -y, z), matching the layout anchors");
    Check(Indices[0] == 0 && Indices[1] == 2 && Indices[2] == 1, "winding reversed for the mirror");
    const JsonValue& Accessor = Out.Find("accessors")->Items[0];
    Check(Accessor.Find("min")->Items[0].Number == -2.0 && Accessor.Find("max")->Items[1].Number == 3.0 &&
              Accessor.Find("min")->Items[2].Number == -1.0,
        "POSITION min/max recomputed in glTF space");
    Check(Out.Find("asset")->Find("generator")->Text.find("frame conversion") != std::string::npos, "generator records the conversion");

    // Fail closed.
    Check(!ConvertGreyboxGltf(TriangleGltf(R"("skins":[{"joints":[0]}],)"), Converted, Stats, Error), "skinned glTF rejected");
    Check(!ConvertGreyboxGltf(TriangleGltf(R"("extensionsUsed":["KHR_draco_mesh_compression"],)"), Converted, Stats, Error),
        "extensions rejected");
    std::string Broken = TriangleGltf();
    Broken.replace(Broken.find("\"count\":3,\"type\":\"VEC3\""), 23, "\"count\":9,\"type\":\"VEC3\"");
    Check(!ConvertGreyboxGltf(Broken, Converted, Stats, Error), "accessor past its bufferView rejected");

    // The committed Outer Reef greybox converts and keeps its triangle count.
    const fs::path Reef = fs::path(DARKARISEN_REPO_ROOT) / "ContentSource/World/Moran/OuterReef/SM_OuterReef_Alpha.gltf";
    Check(ConvertGreyboxGltf(Read(Reef), Converted, Stats, Error) && Stats.Vertices == 48 && Stats.Triangles > 0,
        "ContentSource SM_OuterReef_Alpha converts");
    const fs::path Jake = fs::path(DARKARISEN_REPO_ROOT) / "ContentSource/Characters/Jake/SK_Jake_Alpha.gltf";
    Check(!ConvertGreyboxGltf(Read(Jake), Converted, Stats, Error), "skinned Jake greybox is left to the actor pipeline");
    GltfConversionOptions BindPose;
    BindPose.StripSkinToBindPose = true;
    Check(ConvertGreyboxGltf(Read(Jake), Converted, Stats, Error, BindPose) && Stats.Vertices == 56, "Jake bind pose converts to a static figure");
    Check(JsonReader::Parse(Converted, Out, Error) && !Out.Find("skins") && Out.Find("nodes")->Items.size() == 1 &&
              !Out.Find("meshes")->Items[0].Find("primitives")->Items[0].Find("attributes")->Find("JOINTS_0"),
        "bind pose keeps only the mesh node, without joints");

    Check(ConvertGreyboxGltf(MakePlaceholderFigureGltf(1.8, 0.35, "SM_Placeholder_Figure"), Converted, Stats, Error) &&
              Stats.Vertices == 18 && Stats.Triangles == 32,
        "placeholder figure is a valid greybox");

    {
        std::vector<Vec3d> Positions;
        std::vector<std::uint32_t> Triangles;
        Check(ReadGltfTriangles(MakePlaceholderBoxGltf(2.0, 3.0, 4.0, "SM_Box"), Positions, Triangles, Error) && Positions.size() == 8 &&
                  Triangles.size() == 36 && Positions[6].X == 1.0 && Positions[6].Y == 1.5 && Positions[6].Z == 4.0,
            "triangles read back in the source frame");
        Check(!ReadGltfTriangles(R"({"asset":{"version":"2.0"}})", Positions, Triangles, Error), "glTF without meshes has no triangles");
    }

    // Human pipeline (ArtKitHumans.h): maths, cast lookup, and a real figure, actor and clip from ContentSource/ThirdParty.
    {
        using namespace DarkArisen::Tools::Art;
        Check(std::abs(Atan2(1.0, 1.0) - Pi / 4.0) < 1e-12 && std::abs(Atan2(-1.0, -1.0) + 3.0 * Pi / 4.0) < 1e-12 &&
                  Atan2(0.0, -1.0) == Pi && std::abs(Atan2(0.3, 0.9) - std::atan2(0.3, 0.9)) < 1e-12,
            "Atan2 from basic operations matches atan2");
        Check(PersonFor("crew.bigtom.c07") == "bigtom" && PersonFor("boss.draven_voss") == "draven" &&
                  PersonFor("contact.rexa.draven_broker") == "merchant" && PersonFor("boss.dream_ethan") == "dream_ethan" &&
                  PersonFor("Family marc") == "marc",
            "entity names map onto the cast");
        std::map<std::string, std::string> Cache;
        HumanFactory Humans([&Cache](const std::string& Relative) -> const std::string*
        {
            if (const auto Found = Cache.find(Relative); Found != Cache.end()) return &Found->second;
            const fs::path Path = fs::path(DARKARISEN_REPO_ROOT) / Relative;
            if (!fs::exists(Path)) return nullptr;
            return &(Cache[Relative] = Read(Path));
        });
        Mesh Jake("SM_Art_Person_jake");
        std::vector<ArtFile> Files;
        std::string Problem;
        Check(Humans.BuildFigure("jake", Jake, Files, Problem), "Jake is built from MakeHuman and CMU data");
        double MinZ = 1e9, MaxZ = -1e9, EyesX = 0, BodyX = 0;
        std::size_t Eyes = 0, Body = 0;
        for (const Mesh::Part& Part : Jake.Parts())
        {
            for (const Vertex& V : Part.Vertices)
            {
                MinZ = std::min(MinZ, V.P.Z);
                MaxZ = std::max(MaxZ, V.P.Z);
                if (Part.Mat.Name.find("_Eyes") != std::string::npos) { EyesX += V.P.X; ++Eyes; }
                if (Part.Mat.Name.find("_Skin") != std::string::npos) { BodyX += V.P.X; ++Body; }
            }
        }
        Check(std::abs(MinZ) < 1e-9 && MaxZ > 1.65 && MaxZ < 1.9, "Jake stands on z = 0 at his authored height");
        Check(Eyes > 0 && Body > 0 && EyesX / static_cast<double>(Eyes) > BodyX / static_cast<double>(Body), "Jake faces +X");
        Check(Files.size() >= 3, "Jake's skin, outfit and eye textures are written");
        std::string Actor, Motion;
        Check(Humans.BuildActor("jake", Actor, Files, Problem) && Actor.find("\"skins\"") != std::string::npos &&
                  Actor.find("JOINTS_0") != std::string::npos,
            "skinned actor carries a skin and joint weights");
        Check(Humans.BuildMotion("jake", "02_01", Motion, Problem) && Motion.find("\"animations\"") != std::string::npos,
            "the CMU walk retargets into a motion clip");
        JsonValue Parsed;
        Check(JsonReader::Parse(Actor, Parsed, Error) && JsonReader::Parse(Motion, Parsed, Error), "actor and motion are valid JSON");
        MotionSpec Stand;                                      // standing at ease: where a wrong collarbone showed most (8 cm of shrug)
        Stand.Name = "AN_Test_Idle";
        Stand.Clip = "140_06";
        Stand.From = 14.4;
        Stand.To = 17.4;
        Stand.Loop = true;
        std::string Standing;
        Check(Humans.BuildLibraryMotion(Stand, Standing, Problem), "a standing loop builds");
        for (const char* Side : {"L", "R"})
        {
            double Low = 0, High = 0;
            const bool Known = ShoulderLift(Standing, Side, Low, High);
            Check(Known, "the standing loop says where the collarbones are");
            Check(Known && Low > -0.04 && High < 0.02,
                ("shoulders hang where the body has them, no shrug: " + std::to_string(Low) + " .. " + std::to_string(High) + " m").c_str());
            Check(ShoulderLift(Motion, Side, Low, High) && High - Low > 0.002, "the collarbone follows the swinging arm");
        }
        Check(!Humans.BuildFigure("nobody", Jake, Files, Problem), "unknown people fail closed");
        Check(Actor.find("\"targetNames\":[\"eye-left-closure\"") != std::string::npos && Actor.find("\"sparse\"") != std::string::npos &&
                  Actor.find("_Teeth") != std::string::npos,
            "actor carries the expression units as sparse morph targets, teeth and tongue");

        // Gameplay motion library: timed, mirrored, looped and layered cuts.
        MotionSpec Attack;
        Attack.Name = "AN_Test_LightAttack1";
        Attack.Clip = "02_08";
        Attack.From = 1.15;
        Attack.To = 2.1;
        Attack.Contact = 1.85;
        Attack.ContactAt = 0.27;
        Attack.End = 0.72;
        Attack.Straighten = true;
        std::string Timed;
        Check(Humans.BuildLibraryMotion(Attack, Timed, Problem) && JsonReader::Parse(Timed, Parsed, Error) &&
                  Timed.find("\"max\":[0.72") != std::string::npos && Timed.find("\"name\":\"AN_Test_LightAttack1\",\"samplers\"") != std::string::npos,
            "a timed cut lands on the authored duration");
        MotionSpec Left = Attack;
        Left.Mirror = true;
        std::string Mirrored;
        Check(Humans.BuildLibraryMotion(Left, Mirrored, Problem) && Mirrored != Timed, "a mirrored cut differs from its source");
        MotionSpec Walk;
        Walk.Name = "AN_Test_Walk";
        Walk.Clip = "02_01";
        Walk.From = 0.7;
        Walk.To = 1.8;
        Walk.Loop = true;
        Walk.Blend = 0.25;
        Walk.UpperClip = "02_08";
        Walk.UpperAt = 1.25;
        std::string Cycle;
        Check(Humans.BuildLibraryMotion(Walk, Cycle, Problem) && Cycle.find("\"max\":[1.1") != std::string::npos, "a layered walk cycle builds");
        MotionSpec Bad = Walk;
        Bad.To = 99.0;
        Check(!Humans.BuildLibraryMotion(Bad, Cycle, Problem), "a cut past the clip fails closed");
        Bad = Attack;
        Bad.Contact = 3.0;
        Check(!Humans.BuildLibraryMotion(Bad, Cycle, Problem), "a hit outside its cut fails closed");
    }

    // Open world: every materialised level has a place, land places on land, sea places at sea.
    {
        const auto ReadText = [](const fs::path& P)
        {
            std::ifstream In(P, std::ios::binary);
            return std::string((std::istreambuf_iterator<char>(In)), std::istreambuf_iterator<char>());
        };
        const fs::path Root(DARKARISEN_REPO_ROOT);
        DarkArisen::Tools::Art::ArchipelagoSpec World;
        std::string Problem;
        Check(DarkArisen::Tools::Art::ReadArchipelago(ReadText(Root / "ContentSource/World/Archipelago.json"), World, Problem), "archipelago reads");
        JsonValue Places;
        Check(JsonReader::Parse(ReadText(Root / "ContentSource/World/Places.json"), Places, Problem) && Places.Find("places"), "places read");
        std::map<std::string, const JsonValue*> ByLevel;
        if (Places.Find("places"))
            for (const JsonValue& P : Places.Find("places")->Items) ByLevel[P.Find("level")->Text] = &P;
        for (const auto& Entry : fs::directory_iterator(Root / "Engine/O3DE/DarkArisen/Levels"))
        {
            if (!Entry.is_directory()) continue;
            const std::string Level = Entry.path().filename().string();
            const auto Found = ByLevel.find(Level);
            Check(Found != ByLevel.end(), ("level has a place in the world: " + Level).c_str());
            if (Found == ByLevel.end()) continue;
            const std::string Kind = Found->second->Find("kind")->Text;
            if (Kind != "land" && Kind != "sea") continue;
            const double Z = DarkArisen::Tools::Art::ArchipelagoHeight(World, Found->second->Find("x")->Number, Found->second->Find("y")->Number, nullptr);
            Check(Kind == "land" ? Z > 0.5 : Z < -1.0, (Level + " lies " + (Kind == "land" ? "on land" : "at sea") + " (height " + std::to_string(Z) + " m)").c_str());
        }

        // every named location of the design and every dungeon of the reconciliation stands on land of its region
        JsonValue Locations, Dungeons;
        Check(JsonReader::Parse(ReadText(Root / "ContentSource/World/Locations.json"), Locations, Problem) && Locations.Find("locations"), "locations read");
        Check(JsonReader::Parse(ReadText(Root / "ContentSource/ContentScale/DungeonReconciliation.json"), Dungeons, Problem), "dungeon reconciliation read");
        std::map<std::string, int> DungeonSeen;
        if (Dungeons.Find("namedDungeons") && Dungeons.Find("minorDungeons"))
            for (const char* List : {"namedDungeons", "minorDungeons"})
                for (const JsonValue& D : Dungeons.Find(List)->Items) DungeonSeen[D.Find("id")->Text] = 0;
        std::vector<std::pair<double, double>> DungeonAt;
        std::set<std::string> Ids;
        if (Locations.Find("locations"))
        {
            for (const JsonValue& L : Locations.Find("locations")->Items)
            {
                const std::string Id = L.Find("id")->Text, Kind = L.Find("kind")->Text, Region = L.Find("region")->Text;
                const double X = L.Find("x")->Number, Y = L.Find("y")->Number;
                Check(Ids.insert(Id).second, ("location id is unique: " + Id).c_str());
                int Owner = -1;
                const double Z = DarkArisen::Tools::Art::ArchipelagoHeight(World, X, Y, &Owner);
                Check(Z > 0.3, (Id + " stands on land (height " + std::to_string(Z) + " m)").c_str());
                // sea dungeons (wrecks, reefs, drowned harbours) lie on any coast; the rest on their region's islands
                const bool AnyCoast = Kind == "dungeon" && Region == "OpenSea";
                Check(AnyCoast || (Owner >= 0 && World.Islands[static_cast<std::size_t>(Owner)].Region == Region),
                    (Id + " lies in its region " + Region).c_str());
                Check(!L.Find("source")->Text.empty(), (Id + " names its source").c_str());
                if (Kind == "dungeon")
                {
                    const auto Seen = DungeonSeen.find(Id);
                    Check(Seen != DungeonSeen.end(), (Id + " is a reconciled dungeon").c_str());
                    if (Seen != DungeonSeen.end()) ++Seen->second;
                    for (const auto& [Dx, Dy] : DungeonAt)
                        Check((Dx - X) * (Dx - X) + (Dy - Y) * (Dy - Y) >= 200.0 * 200.0, (Id + " keeps 200 m from the next dungeon").c_str());
                    DungeonAt.push_back({X, Y});
                }
            }
        }
        int Placed = 0;
        for (const auto& [Id, Count] : DungeonSeen)
        {
            Check(Count == 1, ("dungeon placed exactly once: " + Id).c_str());
            Placed += Count == 1 ? 1 : 0;
        }
        Check(Placed == 61, "all 61 dungeons (41 named, 20 minor) have a place in the world");
    }

    // Forged weapons (armoury.py): what the engine and the hand expect of every one that lies in the tree.
    {
        const std::filesystem::path Weapons = std::filesystem::path(DARKARISEN_REPO_ROOT) / "Engine/O3DE/DarkArisen/Assets/Art/Weapons";
        const auto ReadText = [](const std::filesystem::path& Path)
        {
            std::ifstream Stream(Path, std::ios::binary);
            return std::string((std::istreambuf_iterator<char>(Stream)), std::istreambuf_iterator<char>());
        };
        int Forged = 0;
        std::vector<std::filesystem::path> Folders;
        if (std::filesystem::is_directory(Weapons))
            for (const auto& Entry : std::filesystem::directory_iterator(Weapons)) Folders.push_back(Entry.path());
        std::sort(Folders.begin(), Folders.end());
        for (const std::filesystem::path& Folder : Folders)
        {
            const std::string Name = Folder.filename().string();
            std::string Problem;
            JsonValue G;
            Check(Name.starts_with("SM_Art_Weapon_"), (Name + " is named as a weapon of the kit").c_str());
            const bool Read = JsonReader::Parse(ReadText(Folder / (Name + ".gltf")), G, Problem) && G.Find("nodes") && G.Find("meshes") && G.Find("accessors") &&
                G.Find("buffers") && G.Find("images");
            Check(Read, (Name + " is a glTF: " + Problem).c_str());
            if (!Read) continue;
            ++Forged;
            Check(!std::filesystem::exists(Weapons.parent_path() / "Models" / (Name + ".gltf")), (Name + ": the kit's model it supersedes is gone from Models").c_str());
            for (const JsonValue& Image : G.Find("images")->Items)
            {
                const std::filesystem::path Map = Folder / Image.Find("uri")->Text;
                Check(std::filesystem::is_regular_file(Map) && std::filesystem::file_size(Map) > 1000, (Name + " has its map " + Image.Find("uri")->Text).c_str());
            }
            const std::filesystem::path Bin = Folder / G.Find("buffers")->Items[0].Find("uri")->Text;
            Check(std::filesystem::is_regular_file(Bin) &&
                    static_cast<double>(std::filesystem::file_size(Bin)) == G.Find("buffers")->Items[0].Find("byteLength")->Number, (Name + " has its whole buffer").c_str());
            // level of detail n is the node <Name>_lod<n>: O3DE 2605.0 sorts by that ending (Gems/SceneProcessing/Registry/SoftNameSettings.setreg)
            const std::vector<JsonValue>& Nodes = G.Find("nodes")->Items;
            Check(Nodes.size() >= 3 && Nodes.size() <= 6, (Name + " has at least two coarser levels and no more than the engine reads").c_str());
            double Last = 0.0;
            for (std::size_t I = 0; I < Nodes.size(); ++I)
            {
                Check(Nodes[I].Find("name")->Text == Name + (I ? "_lod" + std::to_string(I) : ""), (Name + ": node " + std::to_string(I) + " is named for its level").c_str());
                const JsonValue& Primitive = G.Find("meshes")->Items[static_cast<std::size_t>(Nodes[I].Find("mesh")->Number)].Find("primitives")->Items[0];
                const std::vector<JsonValue>& Accessors = G.Find("accessors")->Items;
                const double Triangles = Accessors[static_cast<std::size_t>(Primitive.Find("indices")->Number)].Find("count")->Number / 3;
                Check(I == 0 ? Triangles >= 200 && Triangles <= 60000 : Triangles < Last * 0.75, (Name + ": level " + std::to_string(I) + " is coarser than the one before").c_str());
                Last = Triangles;
                if (I) continue;
                // the file's axes are (-x, z, y) of the game: the grip is the origin and the weapon lies along +z
                const JsonValue& Position = Accessors[static_cast<std::size_t>(Primitive.Find("attributes")->Find("POSITION")->Number)];
                double Lo[3], Hi[3];
                for (int K = 0; K < 3; ++K)
                {
                    Lo[K] = Position.Find("min")->Items[static_cast<std::size_t>(K)].Number;
                    Hi[K] = Position.Find("max")->Items[static_cast<std::size_t>(K)].Number;
                    Check(Lo[K] <= 0.005 && Hi[K] >= -0.005, (Name + ": the grip is at the origin").c_str());
                }
                Check(Hi[1] - Lo[1] > Hi[0] - Lo[0] && Hi[1] - Lo[1] > Hi[2] - Lo[2] && Hi[1] > 0.05 && Hi[1] - Lo[1] < 3.0, (Name + " lies along the hand's axis, in metres").c_str());
            }
        }
        std::cout << "forged weapons checked: " << Forged << "\n";
    }

    std::cout << (Failures == 0 ? "conversion tests passed\n" : "conversion tests FAILED\n");
    return Failures == 0 ? 0 : 1;
}
