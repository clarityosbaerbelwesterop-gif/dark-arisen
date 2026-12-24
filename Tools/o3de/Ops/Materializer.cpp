#include "Materializer.h"

#include "ArtKit.h"
#include "ArtKitArchipelago.h"
#include "ArtKitCore.h"
#include "Gltf.h"
#include "Hash.h"
#include "Json.h"
#include "O3deIds.h"
#include "Prefab.h"
#include "StoryContracts.h"

#include <DarkArisen/AuthoringEnums.h>
#include <DarkArisen/DarkArisenTypeIds.h>

#include <DarkArisen/Core/CampaignState.h>
#include <DarkArisen/Core/LevelSpawn.h>
#include <DarkArisen/Core/MissionCatalog.h>
#include <DarkArisen/Core/Ocean.h>
#include <DarkArisen/Core/Presentation.h>
#include <DarkArisen/Core/StoryWorld.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iterator>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>

namespace fs = std::filesystem;

namespace DarkArisen::Tools
{
    namespace
    {
        const std::string ProjectDir = "Engine/O3DE/DarkArisen";
        const std::string GreyboxDir = "Assets/Greybox";  // relative to the project (the Asset Processor scan root)
        constexpr int MaterializerVersion = 4;

        // Unreal materialiser constants (DarkArisenMaterializeAlphaCommandlet.cpp, BuildHarlow).
        constexpr const char* HarlowEncounter = "Encounter.HarlowRaid.MainDeck";
        constexpr int HarlowRequiredBoarders = 3;
        constexpr const char* BoarderAnchors[] = {"Boarding.Port.A", "Boarding.Port.B", "Boarding.Starboard.A"};
        constexpr double DravenSilhouetteOffsetCentimetres = 9000.0;

        // Jake (AJakeCharacter: capsule radius 42 cm, half-height 96 cm; camera boom 360 cm).
        constexpr double JakeCapsuleHeight = 1.92;
        constexpr double JakeCapsuleRadius = 0.42;

        // PROVISIONAL authoring defaults: ContentSource gives these beats a point, not a size.
        constexpr Vec3d BeatVolumeSize{6.0, 6.0, 4.0};
        constexpr double FamilyFigureHeight = 1.8;
        constexpr double FamilyFigureRadius = 0.35;
        constexpr Vec3d ManifestCrateSize{0.8, 0.6, 0.5};

        struct ModelRef
        {
            std::string Guid;
            std::uint32_t SubId = 0;
            std::string Hint;
        };

        std::string Lower(std::string Text)
        {
            std::transform(Text.begin(), Text.end(), Text.begin(), [](const char Character)
            {
                return (Character >= 'A' && Character <= 'Z') ? static_cast<char>(Character + ('a' - 'A')) : Character;
            });
            return Text;
        }

        std::string Stem(const std::string& Path)
        {
            return fs::path(Path).stem().string();
        }

        std::string Directory(const std::string& Path)
        {
            return fs::path(Path).parent_path().generic_string();
        }

        class Session
        {
            // Declared first: the art kit below reads its source data through Text() while it is constructed.
            fs::path Repo;
            MaterializeResult& Out;
            std::map<std::string, std::string> Texts;
            std::map<std::string, JsonValue> Parsed;
            std::map<std::string, std::string> Inputs;
            std::map<std::string, std::string> Outputs;
            std::set<std::string> Converted;
            std::map<std::string, std::vector<std::string>> GltfIndex;
            std::map<std::string, JsonValue> Coverage;

        public:
            Session(fs::path InRepo, MaterializeResult& InOut) : Repo(std::move(InRepo)), Out(InOut) {}

            /** Procedural art that replaces greybox visuals (Tools/o3de/Ops/ArtKit.h); people from ContentSource/ThirdParty. */
            Art::Kit Kit{[this](const std::string& Relative) { return Text(Relative); }};

            /** Every art file produced for this run (textures, models), without the weapons that are forged; call once, after the levels. */
            void EmitArt()
            {
                for (const std::string& Problem : Kit.Problems()) Error("art kit: " + Problem);
                for (const Art::ArtFile& File : Kit.Files())
                    if (!Forged(File.ProjectRelative)) Emit(ProjectDir + "/" + File.ProjectRelative, File.Content);
            }

            /** Whether a forged weapon lies in the tree for this model of the kit (.claude/skills/blender/scripts/forge/armoury.py writes
                Assets/Art/Weapons/<Name>/<Name>.gltf). It supersedes the kit's: found by looking, so no list has to be kept. */
            bool Forged(const std::string& ProjectRelative) const
            {
                const std::string Name = Stem(ProjectRelative);
                return Name.starts_with("SM_Art_Weapon_") && fs::is_regular_file(Repo / ProjectDir / "Assets/Art/Weapons" / Name / (Name + ".gltf"));
            }

            bool Ok() const { return Out.Errors.empty(); }
            void Error(std::string Message) { Out.Errors.push_back(std::move(Message)); }

            const std::string* Text(const std::string& Relative)
            {
                if (const auto Found = Texts.find(Relative); Found != Texts.end())
                {
                    return &Found->second;
                }
                std::ifstream Stream(Repo / Relative, std::ios::binary);
                if (!Stream)
                {
                    Error("missing input " + Relative);
                    return nullptr;
                }
                std::string Content((std::istreambuf_iterator<char>(Stream)), std::istreambuf_iterator<char>());
                Inputs[Relative] = Sha256Hex(Content);
                return &Texts.emplace(Relative, std::move(Content)).first->second;
            }

            const JsonValue* Json(const std::string& Relative)
            {
                if (const auto Found = Parsed.find(Relative); Found != Parsed.end())
                {
                    return &Found->second;
                }
                const std::string* Content = Text(Relative);
                if (!Content)
                {
                    return nullptr;
                }
                JsonValue Value;
                std::string Problem;
                if (!JsonReader::Parse(*Content, Value, Problem))
                {
                    Error(Relative + ": " + Problem);
                    return nullptr;
                }
                return &Parsed.emplace(Relative, std::move(Value)).first->second;
            }

            /** Required anchor in centimetres (Unreal TryReadRequiredAnchor semantics). */
            bool Anchor(const std::string& Layout, const std::string& Key, Vec3d& OutCentimetres)
            {
                const JsonValue* Root = Json(Layout);
                const JsonValue* Anchors = Root ? Root->Find("anchors") : nullptr;
                const JsonValue* Value = Anchors ? Anchors->Find(Key) : nullptr;
                if (!Value || !Value->IsArray() || Value->Items.size() != 3)
                {
                    Error(Layout + ": required anchor " + Key + " missing or not [x,y,z]");
                    return false;
                }
                double Components[3] = {};
                for (int Index = 0; Index < 3; ++Index)
                {
                    const JsonValue& Item = Value->Items[static_cast<std::size_t>(Index)];
                    if (!Item.IsNumber() || !std::isfinite(Item.Number))
                    {
                        Error(Layout + ": anchor " + Key + " is not finite");
                        return false;
                    }
                    Components[Index] = Item.Number;
                }
                OutCentimetres = {Components[0], Components[1], Components[2]};
                return true;
            }

            Vec3d World(const std::string& Layout, const std::string& Key)
            {
                Vec3d Centimetres;
                return Anchor(Layout, Key, Centimetres) ? LayoutToWorld(Centimetres) : Vec3d{};
            }

            bool HasOutput(const std::string& Relative) const { return Outputs.count(Relative) != 0; }

            /** ContentSource glTF by asset name (an Unreal object path's last segment); exactly one must exist. */
            std::string FindContentGltf(const std::string& AssetName)
            {
                if (GltfIndex.empty())
                {
                    std::error_code Failure;
                    for (auto It = fs::recursive_directory_iterator(Repo / "ContentSource", Failure);
                         !Failure && It != fs::recursive_directory_iterator(); It.increment(Failure))
                    {
                        if (It->is_regular_file() && It->path().extension() == ".gltf")
                        {
                            const std::string Relative = fs::relative(It->path(), Repo).generic_string();
                            GltfIndex[It->path().stem().string()].push_back(Relative);
                        }
                    }
                }
                const auto Found = GltfIndex.find(AssetName);
                if (Found == GltfIndex.end() || Found->second.size() != 1)
                {
                    Error("geometry " + AssetName + ": expected exactly one ContentSource/**/" + AssetName + ".gltf");
                    return {};
                }
                return Found->second.front();
            }

            /** One row of the 34-mission physical coverage report. */
            void Cover(const std::string& MissionId, const std::string& Level, const std::string& Entry, const std::string& Completion,
                const std::string& Checkpoint, const std::string& Next)
            {
                JsonValue Row = JsonObject();
                Row.Members["level"] = JsonString(Level);
                Row.Members["entry"] = JsonString(Entry);
                Row.Members["completion"] = JsonString(Completion);
                Row.Members["checkpoint"] = JsonString(Checkpoint);
                Row.Members["next"] = JsonString(Next);
                if (!Coverage.emplace(MissionId, std::move(Row)).second) Error("mission " + MissionId + " covered twice");
            }

            const std::map<std::string, JsonValue>& CoverageRows() const { return Coverage; }

            void Emit(const std::string& Relative, std::string Content)
            {
                Outputs[Relative] = Sha256Hex(Content);
                Out.Files.push_back({Relative, std::move(Content)});
            }

            /** Project-relative greybox destination for a ContentSource mesh. */
            static std::string GreyboxPath(const std::string& SourceRelative, const std::string& StemOverride = {})
            {
                std::string Inside = SourceRelative.substr(std::string("ContentSource/").size());
                if (!StemOverride.empty())
                {
                    Inside = Directory(Inside) + "/" + StemOverride + ".gltf";
                }
                return GreyboxDir + "/" + Inside;
            }

            ModelRef Model(const std::string& ProjectRelative)
            {
                const std::string Stem_ = Stem(ProjectRelative);
                return {SourceAssetUuid(ProjectRelative), AtomModelSubId(Stem_), Lower(Directory(ProjectRelative) + "/" + Stem_ + ".azmodel")};
            }

            /**
             * Render model for a ContentSource greybox mesh: its art-kit replacement, a generic art
             * dressing of a boxed world set piece, or else the greybox converted for rendering.
             */
            ModelRef RenderModel(const std::string& SourceRelative, const bool BindPose = false, const std::string& StemOverride = {})
            {
                if (const std::string Art = Kit.ReplacementFor(SourceRelative); !Art.empty())
                {
                    Text(SourceRelative);  // still an input: its volumes carry the collision
                    return Model(Art);
                }
                if (SourceRelative.rfind("ContentSource/World/", 0) == 0 && SourceRelative.find("Terrain") == std::string::npos)
                {
                    if (const std::string* Source = Text(SourceRelative))
                    {
                        if (const std::string Art = Kit.Dress(SourceRelative, *Source); !Art.empty()) return Model(Art);
                    }
                }
                return GreyboxModel(SourceRelative, BindPose, StemOverride);
            }

            /** Converts a ContentSource greybox mesh for rendering. */
            ModelRef GreyboxModel(const std::string& SourceRelative, const bool BindPose = false, const std::string& StemOverride = {})
            {
                const std::string Destination = GreyboxPath(SourceRelative, StemOverride);
                if (!Converted.count(Destination))
                {
                    const std::string* Source = Text(SourceRelative);
                    if (!Source)
                    {
                        return {};
                    }
                    std::string Result;
                    std::string Problem;
                    GltfConversionStats Stats;
                    GltfConversionOptions Options;
                    Options.StripSkinToBindPose = BindPose;
                    if (!ConvertGreyboxGltf(*Source, Result, Stats, Problem, Options))
                    {
                        Error(SourceRelative + ": " + Problem);
                        return {};
                    }
                    Emit(ProjectDir + "/" + Destination, std::move(Result));
                    Converted.insert(Destination);
                }
                return Model(Destination);
            }

            ModelRef GeneratedModel(const std::string& Name, const std::string& SourceFrameGltf)
            {
                const std::string Destination = GreyboxDir + "/Placeholders/" + Name + ".gltf";
                if (!Converted.count(Destination))
                {
                    std::string Result;
                    std::string Problem;
                    GltfConversionStats Stats;
                    if (!ConvertGreyboxGltf(SourceFrameGltf, Result, Stats, Problem))
                    {
                        Error(Name + ": " + Problem);
                        return {};
                    }
                    Emit(ProjectDir + "/" + Destination, std::move(Result));
                    Converted.insert(Destination);
                }
                return Model(Destination);
            }

            /**
             * Collision copy of a greybox mesh with a PhysX-only scene manifest: the copy yields a
             * triangle-mesh .pxmesh and no render model. Sub-id: SceneBuilderWorker::BuildSubId of
             * AZ::Uuid::CreateName(group id string).
             */
            ModelRef CollisionMesh(const std::string& SourceRelative, const std::string& StemOverride = {})
            {
                if (const std::string* Art = Kit.CollisionFor(SourceRelative))
                {
                    Text(SourceRelative);
                    return ArtCollision("Assets/Art/Collision/" + (StemOverride.empty() ? Stem(SourceRelative) : StemOverride) + "_Collision.gltf", *Art);
                }
                const std::string BaseStem = StemOverride.empty() ? Stem(SourceRelative) : StemOverride;
                const std::string Destination = GreyboxPath(SourceRelative, BaseStem + "_Collision");
                const std::string GroupId = AzUuidFromName("DarkArisen.PhysXMeshGroup:" + Lower(Destination));
                if (!Converted.count(Destination))
                {
                    const std::string* Source = Text(SourceRelative);
                    if (!Source)
                    {
                        return {};
                    }
                    std::string Result;
                    std::string Problem;
                    GltfConversionStats Stats;
                    if (!ConvertGreyboxGltf(*Source, Result, Stats, Problem))
                    {
                        Error(SourceRelative + ": " + Problem);
                        return {};
                    }
                    Emit(ProjectDir + "/" + Destination, std::move(Result));
                    Emit(ProjectDir + "/" + Destination + ".assetinfo", PhysXManifest(GroupId, Stem(Destination)));
                    Converted.insert(Destination);
                }
                return PhysXRef(Destination, GroupId);
            }

            /** Art-kit collision (spec glTF, already in the art frame) with the same PhysX-only manifest. */
            ModelRef ArtCollision(const std::string& Destination, const std::string& Gltf)
            {
                const std::string GroupId = AzUuidFromName("DarkArisen.PhysXMeshGroup:" + Lower(Destination));
                if (!Converted.count(Destination))
                {
                    Emit(ProjectDir + "/" + Destination, Gltf);
                    Emit(ProjectDir + "/" + Destination + ".assetinfo", PhysXManifest(GroupId, Stem(Destination)));
                    Converted.insert(Destination);
                }
                return PhysXRef(Destination, GroupId);
            }

            static ModelRef PhysXRef(const std::string& Destination, const std::string& GroupId)
            {
                const std::array<std::uint8_t, 20> Digest = Sha1(GroupId);
                const std::uint32_t SubId = static_cast<std::uint32_t>(Digest[0]) | (static_cast<std::uint32_t>(Digest[1]) << 8) |
                    (static_cast<std::uint32_t>(Digest[2]) << 16) | (static_cast<std::uint32_t>(Digest[3]) << 24);
                return {SourceAssetUuid(Destination), SubId, Lower(Directory(Destination) + "/" + Stem(Destination) + ".pxmesh")};
            }

            /** Art figure for a named person (placeholder figures had one shared prism). */
            ModelRef Figure(const std::string& EntityName) { return Model(Kit.FigureFor(EntityName)); }
            ModelRef Prop(const std::string& PlaceholderName) { return Model(Kit.Prop(PlaceholderName)); }

            std::string Manifest() const
            {
                JsonValue Root = JsonObject();
                Root.Members["tool"] = JsonString("DarkArisenO3DE materialize");
                Root.Members["version"] = JsonNumber(MaterializerVersion);
                JsonValue InputList = JsonObject();
                for (const auto& [Path, Hash] : Inputs) InputList.Members[Path] = JsonString(Hash);
                JsonValue OutputList = JsonObject();
                for (const auto& [Path, Hash] : Outputs) OutputList.Members[Path] = JsonString(Hash);
                Root.Members["inputs"] = std::move(InputList);
                Root.Members["outputs"] = std::move(OutputList);
                return JsonWriter::Write(Root, 2);
            }

        private:

            static std::string PhysXManifest(const std::string& GroupId, const std::string& Name)
            {
                // Layout of a PhysX mesh group as the O3DE scene settings write it. A non-empty
                // unselected list that names no node selects every mesh node (SceneGraphSelector).
                JsonValue Slot = JsonObject();
                Slot.Members["Name"] = JsonString("Entire object");
                JsonValue Slots = JsonArray();
                Slots.Items.push_back(std::move(Slot));
                JsonValue Materials = JsonObject();
                Materials.Members["Slots"] = std::move(Slots);
                JsonValue Unselected = JsonArray();
                Unselected.Items.push_back(JsonString("DarkArisen.NoNode"));
                JsonValue Selection = JsonObject();
                Selection.Members["unselectedNodes"] = std::move(Unselected);
                JsonValue Group = JsonObject();
                Group.Members["$type"] = JsonString("{5B03C8E6-8CEE-4DA0-A7FA-CD88689DD45B} MeshGroup");
                Group.Members["id"] = JsonString(GroupId);
                Group.Members["name"] = JsonString(Name);
                Group.Members["NodeSelectionList"] = std::move(Selection);
                Group.Members["export method"] = JsonNumber(0);  // TriMesh
                Group.Members["PhysicsMaterialSlots"] = std::move(Materials);
                JsonValue Values = JsonArray();
                Values.Items.push_back(std::move(Group));
                JsonValue Root = JsonObject();
                Root.Members["values"] = std::move(Values);
                return JsonWriter::Write(Root, 4);
            }
        };

        // ----------------------------------------------------------------------------- components

        JsonValue MeshComponent(const ModelRef& Model)
        {
            JsonValue Configuration = JsonObject();
            Configuration.Members["ModelAsset"] = AssetReference(Model.Guid, Model.SubId, Model.Hint);
            JsonValue Controller = JsonObject();
            Controller.Members["Configuration"] = std::move(Configuration);
            JsonValue Body = JsonObject();
            Body.Members["Controller"] = std::move(Controller);
            return Body;
        }

        JsonValue MaterialSlots()
        {
            JsonValue Slot = JsonObject();
            Slot.Members["Name"] = JsonString("Entire object");
            JsonValue Slots = JsonArray();
            Slots.Items.push_back(std::move(Slot));
            JsonValue Materials = JsonObject();
            Materials.Members["Slots"] = std::move(Slots);
            return Materials;
        }

        JsonValue ColliderConfiguration(const bool Trigger, const Vec3d& Offset = {})
        {
            JsonValue Configuration = JsonObject();
            Configuration.Members["MaterialSlots"] = MaterialSlots();
            if (Trigger)
            {
                Configuration.Members["Trigger"] = JsonBool(true);
                Configuration.Members["InSceneQueries"] = JsonBool(false);
            }
            if (Offset.X != 0.0 || Offset.Y != 0.0 || Offset.Z != 0.0)
            {
                Configuration.Members["Position"] = JsonVector(Offset);
            }
            return Configuration;
        }

        void AddBoxCollider(PrefabBuilder& Prefab, const std::string& Entity, const Vec3d& Size, const bool Trigger, const Vec3d& Offset = {})
        {
            JsonValue Box = JsonObject();
            Box.Members["Configuration"] = JsonVector(Size);
            JsonValue Shape = JsonObject();
            Shape.Members["ShapeType"] = JsonNumber(1);  // Physics::ShapeType::Box
            Shape.Members["Box"] = std::move(Box);
            JsonValue Body = JsonObject();
            Body.Members["ColliderConfiguration"] = ColliderConfiguration(Trigger, Offset);
            Body.Members["ShapeConfiguration"] = std::move(Shape);
            Prefab.AddComponent(Entity, "EditorStaticRigidBodyComponent");
            Prefab.AddComponent(Entity, "EditorColliderComponent", std::move(Body));
        }

        void AddCapsuleCollider(PrefabBuilder& Prefab, const std::string& Entity, const double Height, const double Radius)
        {
            JsonValue Capsule = JsonObject();
            Capsule.Members["Height"] = JsonNumber(Height);
            Capsule.Members["Radius"] = JsonNumber(Radius);
            JsonValue Shape = JsonObject();
            Shape.Members["ShapeType"] = JsonNumber(2);  // Physics::ShapeType::Capsule
            Shape.Members["Capsule"] = std::move(Capsule);
            JsonValue Body = JsonObject();
            Body.Members["ColliderConfiguration"] = ColliderConfiguration(false, {0.0, 0.0, Height / 2.0});
            Body.Members["ShapeConfiguration"] = std::move(Shape);
            Prefab.AddComponent(Entity, "EditorStaticRigidBodyComponent");
            Prefab.AddComponent(Entity, "EditorColliderComponent", std::move(Body));
        }

        void AddMeshCollider(PrefabBuilder& Prefab, const std::string& Entity, const ModelRef& Collision)
        {
            JsonValue Proxy = JsonObject();
            Proxy.Members["Asset"] = AssetReference(Collision.Guid, Collision.SubId, Collision.Hint);
            JsonValue Shape = JsonObject();
            Shape.Members["PhysicsAsset"] = std::move(Proxy);
            JsonValue Body = JsonObject();
            Body.Members["ColliderConfiguration"] = ColliderConfiguration(false);
            Body.Members["ShapeConfiguration"] = std::move(Shape);
            Prefab.AddComponent(Entity, "EditorStaticRigidBodyComponent");
            Prefab.AddComponent(Entity, "EditorMeshColliderComponent", std::move(Body));
        }

        void AddCharacterPhysics(PrefabBuilder& Prefab, const std::string& Entity)
        {
            JsonValue Capsule = JsonObject();
            Capsule.Members["Height"] = JsonNumber(JakeCapsuleHeight);
            Capsule.Members["Radius"] = JsonNumber(JakeCapsuleRadius);
            JsonValue Shape = JsonObject();
            Shape.Members["ShapeType"] = JsonNumber(2);
            Shape.Members["Capsule"] = std::move(Capsule);
            JsonValue Body = JsonObject();
            Body.Members["ShapeConfig"] = std::move(Shape);
            Prefab.AddComponent(Entity, "EditorCharacterControllerComponent", std::move(Body));
            Prefab.AddComponent(Entity, "{3BA7C3CB-C471-4230-8EC9-9EC4C529436F} EditorCharacterGameplayComponent");
        }

        JsonValue StoryTrigger(const StorySignal Signal, const std::string& Argument = {}, const int IntegerArgument = 0,
            const bool RequiresInteract = false)
        {
            JsonValue Fields = JsonObject();
            Fields.Members["Signal"] = JsonNumber(static_cast<int>(Signal));
            Fields.Members["Argument"] = JsonString(Argument);
            Fields.Members["IntegerArgument"] = JsonNumber(IntegerArgument);
            Fields.Members["RequiresInteract"] = JsonBool(RequiresInteract);
            Fields.Members["OneShot"] = JsonBool(true);
            return Fields;
        }

        void AddGame(PrefabBuilder& Prefab, const std::string& Entity, const char* TypeId, const char* Name, JsonValue Fields = JsonObject())
        {
            Prefab.AddGameComponent(Entity, TypeId, Name, std::move(Fields));
        }

        /** Time of day per region: the sun's pitch and heading (DefaultLevel light, rotated). */
        struct SunPreset
        {
            double Pitch = -38.0;   // Moran: late morning, long enough shadows to read form
            double Heading = -15.81;
        };
        constexpr SunPreset RexaEvening{-17.0, -38.0};

        /** Sun and sky copied from the project's DefaultLevel (O3DE 2605.0 template), sun set to the region's time of day. */
        void AddEnvironment(Session& Work, PrefabBuilder& Prefab, const SunPreset& Sun = {})
        {
            const JsonValue* Default = Work.Json(ProjectDir + "/Levels/DefaultLevel/DefaultLevel.prefab");
            const JsonValue* Entities = Default ? Default->Find("Entities") : nullptr;
            if (!Entities)
            {
                Work.Error("DefaultLevel.prefab has no entities to take the sun and sky from");
                return;
            }
            static const std::set<std::string> Companions = {"EditorDisabledCompositionComponent", "EditorEntityIconComponent",
                "EditorEntitySortComponent", "EditorInspectorComponent", "EditorLockComponent", "EditorOnlyEntityComponent",
                "EditorPendingCompositionComponent", "EditorVisibilityComponent"};
            for (const char* Wanted : {"Sun", "Global Sky"})
            {
                const JsonValue* Source = nullptr;
                for (const auto& [Alias, Entity] : Entities->Members)
                {
                    const JsonValue* Name = Entity.Find("Name");
                    if (Name && Name->Text == Wanted) Source = &Entity;
                }
                if (!Source)
                {
                    Work.Error(std::string("DefaultLevel.prefab has no entity ") + Wanted);
                    continue;
                }
                Vec3d Translate;
                Vec3d Rotate;
                std::vector<const JsonValue*> Copied;
                for (const auto& [Key, Component] : Source->Find("Components")->Members)
                {
                    const std::string Type = Component.Find("$type") ? Component.Find("$type")->Text : "";
                    if (Companions.count(Type)) continue;
                    if (Type.find("TransformComponent") != std::string::npos)
                    {
                        const JsonValue* Data = Component.Find("Transform Data");
                        const auto Read = [](const JsonValue* Array, Vec3d& Target)
                        {
                            if (Array && Array->IsArray() && Array->Items.size() == 3)
                                Target = {Array->Items[0].Number, Array->Items[1].Number, Array->Items[2].Number};
                        };
                        if (Data)
                        {
                            Read(Data->Find("Translate"), Translate);
                            Read(Data->Find("Rotate"), Rotate);
                        }
                        continue;
                    }
                    Copied.push_back(&Component);
                }
                if (std::string(Wanted) == "Sun")
                {
                    Rotate.X = Sun.Pitch;
                    Rotate.Z = Sun.Heading;
                }
                const std::string Entity = Prefab.AddEntity(Wanted, Translate, Rotate);
                for (const JsonValue* Component : Copied)
                {
                    JsonValue Body = *Component;
                    const std::string Type = Body.Find("$type")->Text;
                    Body.Members.erase("$type");
                    Body.Members.erase("Id");
                    Prefab.AddComponent(Entity, Type, std::move(Body));
                }
            }
        }

        /**
         * The ocean material: DarkArisenOcean.materialtype with the wave constants of the sea state
         * OceanComponent starts with (Core::SeaState defaults), so drawn and simulated waves match.
         */
        ModelRef OceanMaterial(Session& Work)
        {
            const std::string Relative = "Assets/Materials/DarkArisenOcean.material";
            if (!Work.HasOutput(ProjectDir + "/" + Relative))
            {
                const Core::OceanSurface Surface{Core::SeaState{}};
                const std::vector<float> Constants = Surface.PackShaderConstants();
                JsonValue Values = JsonObject();
                for (std::size_t Wave = 0; Wave < Constants.size() / 4; ++Wave)
                {
                    JsonValue Vector = JsonArray();
                    for (std::size_t Component = 0; Component < 4; ++Component)
                    {
                        Vector.Items.push_back(JsonNumber(static_cast<double>(Constants[Wave * 4 + Component])));
                    }
                    Values.Members["waves.w" + std::to_string(Wave)] = std::move(Vector);
                }
                JsonValue Material = JsonObject();
                Material.Members["materialType"] = JsonString("Types/DarkArisenOcean.materialtype");
                Material.Members["materialTypeVersion"] = JsonNumber(1);
                Material.Members["propertyValues"] = std::move(Values);
                Work.Emit(ProjectDir + "/" + Relative, JsonWriter::Write(Material, 4));
            }
            return {SourceAssetUuid(Relative), 0, Lower("Assets/Materials/DarkArisenOcean.azmaterial")};
        }

        /** EditorMaterialComponent replacing every slot of the entity's model with one project material. */
        void AddMaterialOverride(PrefabBuilder& Prefab, const std::string& Entity, const std::string& MaterialRelative)
        {
            const std::string Product = Lower(Directory(MaterialRelative) + "/" + Stem(MaterialRelative) + ".azmaterial");
            JsonValue Assignment = JsonObject();
            Assignment.Members["MaterialAsset"] = AssetReference(SourceAssetUuid(MaterialRelative), 0, Product);
            JsonValue Override = JsonObject();
            Override.Members["Key"] = JsonObject();
            Override.Members["Value"] = std::move(Assignment);
            JsonValue Materials = JsonArray();
            Materials.Items.push_back(std::move(Override));
            JsonValue Configuration = JsonObject();
            Configuration.Members["materials"] = std::move(Materials);
            JsonValue Controller = JsonObject();
            Controller.Members["Configuration"] = std::move(Configuration);
            JsonValue Body = JsonObject();
            Body.Members["Controller"] = std::move(Controller);
            Prefab.AddComponent(Entity, "EditorMaterialComponent", std::move(Body));
        }

        void AddSea(Session& Work, PrefabBuilder& Prefab)
        {
            const std::string Sea = Prefab.AddEntity("Sea", {});
            AddGame(Prefab, Sea, OceanComponentTypeId, "OceanComponent");  // component defaults = Core::SeaState{}

            // Visible water: 100 m tiles at 1 m around the play area, 400 m tiles at 8 m to the horizon.
            const ModelRef Material = OceanMaterial(Work);
            JsonValue Override = JsonObject();
            Override.Members["Key"] = JsonObject();
            JsonValue Assignment = JsonObject();
            Assignment.Members["MaterialAsset"] = AssetReference(Material.Guid, 0, Material.Hint);
            Override.Members["Value"] = std::move(Assignment);
            JsonValue Materials = JsonArray();
            Materials.Items.push_back(std::move(Override));
            const auto AddTile = [&Prefab, &Materials](const std::string& Name, const Vec3d& Where, const ModelRef& Tile)
            {
                const std::string Entity = Prefab.AddEntity(Name, Where, {}, "");
                Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Tile));
                JsonValue Configuration = JsonObject();
                Configuration.Members["materials"] = Materials;
                JsonValue Controller = JsonObject();
                Controller.Members["Configuration"] = std::move(Configuration);
                JsonValue Body = JsonObject();
                Body.Members["Controller"] = std::move(Controller);
                Prefab.AddComponent(Entity, "EditorMaterialComponent", std::move(Body));
            };
            const ModelRef Near = Work.GeneratedModel("SM_OceanTile_Near", MakeOceanGridGltf(100.0, 100, "SM_OceanTile_Near"));
            const ModelRef Far = Work.GeneratedModel("SM_OceanTile_Far", MakeOceanGridGltf(400.0, 50, "SM_OceanTile_Far"));
            for (int Row = 0; Row < 4; ++Row)
            {
                for (int Column = 0; Column < 4; ++Column)
                {
                    AddTile("Ocean Near " + std::to_string(Row) + std::to_string(Column),
                        {-150.0 + 100.0 * Column, -150.0 + 100.0 * Row, 0.0}, Near);
                }
            }
            for (int Row = -1; Row <= 1; ++Row)
            {
                for (int Column = -1; Column <= 1; ++Column)
                {
                    if (Row == 0 && Column == 0) continue;
                    AddTile("Ocean Far " + std::to_string(Row + 1) + std::to_string(Column + 1), {400.0 * Column, 400.0 * Row, 0.0}, Far);
                }
            }
        }

        void AddStaticMesh(PrefabBuilder& Prefab, const std::string& Name, const Vec3d& Where, const ModelRef& Model)
        {
            const std::string Entity = Prefab.AddEntity(Name, Where);
            Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Model));
        }

        // ------------------------------------------------------------------ set dressing
        // Props and lights of the open-source alpha batch (ContentSource/OpenSource3D/README.md): committed
        // glTF placed as dressing next to the authored route, never on it. Only large pieces are solid.

        struct DressingProp
        {
            const char* Stem;
            const char* Folder;   // Props or Lighting (Assets/Art/<Folder>/OpenSource3D)
            double Lift;          // brings the model's lowest point onto the ground
            Vec3d Solid;          // box collider (world metres, before yaw); zero for walk-through dressing
        };

        constexpr DressingProp DressingProps[] = {
            {"SM_cargo_crate", "Props", -0.01, {}},
            {"SM_oak_barrel", "Props", -0.12, {}},
            {"SM_black_powder_keg", "Props", -0.12, {}},
            {"SM_cannonball_stack", "Props", 0.0, {}},
            {"SM_rope_coil", "Props", -0.04, {}},
            {"SM_anchor", "Props", -0.09, {}},
            {"SM_fishing_net", "Props", -0.07, {}},
            {"SM_weapon_rack", "Props", 0.0, {}},
            {"SM_dock_crane", "Props", 0.36, {2.85, 1.0, 4.2}},
            {"SM_market_stall", "Props", 0.0, {2.2, 1.5, 2.5}},
            {"SM_forge_anvil", "Props", 0.02, {1.2, 0.5, 0.8}},
            {"SM_chart_table", "Props", 0.0, {1.35, 0.82, 0.9}},
            {"L_harbor_lantern", "Lighting", 0.0, {}},
            {"L_forge_brazier", "Lighting", -0.08, {}},
        };

        /** Ground under a point: the highest upward-facing triangle of a greybox (source frame) near a reference height. */
        class GroundSampler
        {
        public:
            GroundSampler() = default;
            GroundSampler(Session& Work, const std::string& SourceRelative)
            {
                const std::string* Text = Work.Text(SourceRelative);
                std::string Problem;
                std::vector<Vec3d> Positions;
                if (!Text || !ReadGltfTriangles(*Text, Positions, Indices, Problem))
                {
                    Work.Error(SourceRelative + ": ground sampling: " + Problem);
                    return;
                }
                for (const Vec3d& P : Positions) Points.push_back({P.X, -P.Y, P.Z});  // source frame to world: mirror Y
            }
            double Height(const double X, const double Y, const double Near) const
            {
                double Best = -1e30;
                for (std::size_t T = 0; T + 2 < Indices.size(); T += 3)
                {
                    const Vec3d& A = Points[Indices[T]];
                    const Vec3d& B = Points[Indices[T + 1]];
                    const Vec3d& C = Points[Indices[T + 2]];
                    const double Area = (B.X - A.X) * (C.Y - A.Y) - (C.X - A.X) * (B.Y - A.Y);
                    if (std::abs(Area) < 1e-9) continue;
                    const double W1 = ((X - A.X) * (C.Y - A.Y) - (C.X - A.X) * (Y - A.Y)) / Area;
                    const double W2 = ((B.X - A.X) * (Y - A.Y) - (X - A.X) * (B.Y - A.Y)) / Area;
                    if (W1 < 0.0 || W2 < 0.0 || W1 + W2 > 1.0) continue;
                    // Upward-facing only, and not a roof or tree top far above the reference.
                    const double Nx = (B.Y - A.Y) * (C.Z - A.Z) - (B.Z - A.Z) * (C.Y - A.Y);
                    const double Ny = (B.Z - A.Z) * (C.X - A.X) - (B.X - A.X) * (C.Z - A.Z);
                    const double Nz = std::abs(Area) / std::sqrt(Area * Area + Nx * Nx + Ny * Ny);
                    if (Nz < 0.6) continue;
                    const double Z = A.Z + W1 * (B.Z - A.Z) + W2 * (C.Z - A.Z);
                    if (Z > Near + 1.5 || Z < Near - 3.0) continue;
                    Best = std::max(Best, Z);
                }
                return Best > -1e29 ? Best : Near;
            }
        private:
            std::vector<Vec3d> Points;
            std::vector<std::uint32_t> Indices;
        };

        void AddProp(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const std::string_view Stem, const Vec3d& At, const double YawDegrees)
        {
            const DressingProp* Info = nullptr;
            for (const DressingProp& P : DressingProps)
            {
                if (Stem == P.Stem) Info = &P;
            }
            if (!Info)
            {
                Work.Error("unknown dressing prop " + std::string(Stem));
                return;
            }
            const std::string Path = std::string("Assets/Art/") + Info->Folder + "/OpenSource3D/" + Info->Stem + ".gltf";
            if (!Work.Text(ProjectDir + "/" + Path)) return;  // records the input, reports a missing file
            const std::string Entity = Prefab.AddEntity(Name, {At.X, At.Y, At.Z + Info->Lift}, {0.0, 0.0, YawDegrees});
            Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Path)));
            if (Info->Solid.Z > 0.0) AddBoxCollider(Prefab, Entity, Info->Solid, false, {0.0, 0.0, Info->Solid.Z / 2.0 - Info->Lift});
        }

        struct DressingSpot
        {
            const char* Anchor;
            double Dx, Dy;   // world metres from the anchor
            double Yaw;      // degrees
            const char* Stem;
        };

        /** Authored dressing around layout anchors, stood on the level's ground. */
        void DressAnchors(Session& Work, PrefabBuilder& Prefab, const std::string& Layout, const GroundSampler& Ground,
            const std::vector<DressingSpot>& Spots)
        {
            int Index = 0;
            for (const DressingSpot& Spot : Spots)
            {
                const Vec3d Anchor = Work.World(Layout, Spot.Anchor);
                const double X = Anchor.X + Spot.Dx, Y = Anchor.Y + Spot.Dy;
                AddProp(Work, Prefab, "Dressing " + std::to_string(++Index) + " " + Spot.Stem, Spot.Stem, {X, Y, Ground.Height(X, Y, Anchor.Z)}, Spot.Yaw);
            }
        }

        std::string AddJake(Session& Work, PrefabBuilder& Prefab, const Vec3d& Where)
        {
            const std::string Jake = Prefab.AddEntity("Jake", Where);
            AddCharacterPhysics(Prefab, Jake);
            Prefab.AddComponent(Jake, "AZ::Render::EditorMeshComponent",
                MeshComponent(Work.RenderModel("ContentSource/Characters/Jake/SK_Jake_Alpha.gltf", true, "SK_Jake_Alpha_BindPose")));
            JsonValue Combatant = JsonObject();
            Combatant.Members["CombatantId"] = JsonString("character.jake");
            Combatant.Members["RallyEnabled"] = JsonBool(true);  // AJakeCharacter: HealthComponent->bRallyEnabled
            AddGame(Prefab, Jake, CombatantComponentTypeId, "CombatantComponent", std::move(Combatant));
            AddGame(Prefab, Jake, JakeInputComponentTypeId, "JakeInputComponent");
            AddGame(Prefab, Jake, SwimmerComponentTypeId, "SwimmerComponent");
            AddGame(Prefab, Jake, LockOnComponentTypeId, "LockOnComponent");
            // Follow camera: its own entity driven by the camera rig (Unreal boom 360 cm, shoulder offset).
            const std::string Camera = Prefab.AddEntity("Jake Camera", {Where.X + 0.45, Where.Y - 3.6, Where.Z + 1.66});
            JsonValue Configuration = JsonObject();
            Configuration.Members["Field of View"] = JsonNumber(60.0);
            JsonValue Controller = JsonObject();
            Controller.Members["Configuration"] = std::move(Configuration);
            JsonValue CameraBody = JsonObject();
            CameraBody.Members["Controller"] = std::move(Controller);
            Prefab.AddComponent(Camera, "{CA11DA46-29FF-4083-B5F6-E02C3A8C3A3D} EditorCameraComponent", std::move(CameraBody));
            JsonValue Rig = JsonObject();
            Rig.Members["Target"] = JsonString(Jake);
            AddGame(Prefab, Camera, CameraRigComponentTypeId, "CameraRigComponent", std::move(Rig));
            return Jake;
        }

        JsonValue SpawnPoint(const std::string& SpawnId, const std::string& Anchor, const Core::SpawnRule Rule)
        {
            JsonValue Point = JsonObject();
            Point.Members["SpawnId"] = JsonString(SpawnId);
            Point.Members["Anchor"] = JsonString(Anchor);
            Point.Members["Rule"] = JsonNumber(static_cast<int>(Rule));
            return Point;
        }

        std::string AnchorEntity(Session& Work, PrefabBuilder& Prefab, const std::string& Layout, const std::string& Key)
        {
            return Prefab.AddEntity("Anchor " + Key, Work.World(Layout, Key));
        }

        // ----------------------------------------------------------------------------- presentation

        bool ReadPresentation(Session& Work, JsonValue& OutSequences)
        {
            const std::string Relative = "ContentSource/Opening/HarlowOpeningPresentation.json";
            const JsonValue* Root = Work.Json(Relative);
            const JsonValue* Sequences = Root ? Root->Find("sequences") : nullptr;
            if (!Sequences || !Sequences->IsArray())
            {
                Work.Error(Relative + ": sequences missing");
                return false;
            }
            std::vector<Core::PresentationSequence> Core_;
            OutSequences = JsonArray();
            for (const JsonValue& Sequence : Sequences->Items)
            {
                Core::PresentationSequence Parsed;
                const JsonValue* Id = Sequence.Find("id");
                const JsonValue* Duration = Sequence.Find("duration");
                const JsonValue* Beats = Sequence.Find("beats");
                if (!Id || !Id->IsString() || !Duration || !Duration->IsNumber() || !Beats || !Beats->IsArray())
                {
                    Work.Error(Relative + ": sequence needs id, duration and beats");
                    return false;
                }
                Parsed.Id = Id->Text;
                Parsed.Duration = Duration->Number;
                if (const JsonValue* Control = Sequence.Find("playerControl")) Parsed.PlayerControl = Control->Text;
                if (const JsonValue* Camera = Sequence.Find("camera")) Parsed.Camera = Camera->Text;
                JsonValue BeatList = JsonArray();
                for (const JsonValue& Beat : Beats->Items)
                {
                    Core::PresentationBeat Item;
                    const JsonValue* Time = Beat.Find("t");
                    if (!Time || !Time->IsNumber())
                    {
                        Work.Error(Relative + ": beat without time in " + Parsed.Id);
                        return false;
                    }
                    Item.Time = Time->Number;
                    if (const JsonValue* Shot = Beat.Find("shot")) { Item.Kind = Core::BeatKind::Shot; Item.Text = Shot->Text; }
                    else if (const JsonValue* Subtitle = Beat.Find("subtitle"))
                    {
                        Item.Kind = Core::BeatKind::Subtitle;
                        const JsonValue* Speaker = Subtitle->Find("speaker");
                        const JsonValue* Line = Subtitle->Find("text");
                        Item.Speaker = Speaker ? Speaker->Text : "";
                        Item.Text = Line ? Line->Text : "";
                    }
                    else if (const JsonValue* Event = Beat.Find("event")) { Item.Kind = Core::BeatKind::Event; Item.Text = Event->Text; }
                    else if (const JsonValue* Callback = Beat.Find("callback")) { Item.Kind = Core::BeatKind::Callback; Item.Text = Callback->Text; }
                    else if (Beat.Find("actors")) { Item.Kind = Core::BeatKind::Actors; }
                    else
                    {
                        Work.Error(Relative + ": unknown beat in " + Parsed.Id);
                        return false;
                    }
                    JsonValue Written = JsonObject();
                    Written.Members["Time"] = JsonNumber(Item.Time);
                    Written.Members["Kind"] = JsonNumber(static_cast<int>(Item.Kind));
                    Written.Members["Speaker"] = JsonString(Item.Speaker);
                    Written.Members["Text"] = JsonString(Item.Text);
                    BeatList.Items.push_back(std::move(Written));
                    Parsed.Beats.push_back(std::move(Item));
                }
                JsonValue Written = JsonObject();
                Written.Members["Id"] = JsonString(Parsed.Id);
                Written.Members["Duration"] = JsonNumber(Parsed.Duration);
                Written.Members["PlayerControl"] = JsonString(Parsed.PlayerControl);
                Written.Members["Camera"] = JsonString(Parsed.Camera);
                Written.Members["Beats"] = std::move(BeatList);
                OutSequences.Items.push_back(std::move(Written));
                Core_.push_back(std::move(Parsed));
            }
            std::vector<std::string> Problems;
            if (!Core::ValidatePresentation(Core_, Problems))
            {
                for (const std::string& Problem : Problems) Work.Error(Relative + ": " + Problem);
                return false;
            }
            return true;
        }

        // ----------------------------------------------------------------------------- levels

        std::string BuildHarlow(Session& Work)
        {
            const std::string Layout = "ContentSource/Ships/Harlow/HarlowShip_GameplayLayout.json";
            PrefabBuilder Prefab("L_HarlowOpening");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);

            AddStaticMesh(Prefab, "Harlow Merchant Ship", {}, Work.RenderModel("ContentSource/Ships/Harlow/SM_HarlowMerchantShip_Alpha.gltf"));
            const std::string Deck = Prefab.AddEntity("Harlow Walkable Collision", {});
            AddMeshCollider(Prefab, Deck, Work.CollisionMesh("ContentSource/Ships/Harlow/SM_HarlowShip_WalkableCollision_Alpha.gltf"));
            Vec3d Draven;
            if (Work.Anchor(Layout, "Draven.Arrival", Draven))
            {
                AddStaticMesh(Prefab, "Draven Raid Silhouette", LayoutToWorld({Draven.X + DravenSilhouetteOffsetCentimetres, Draven.Y, Draven.Z}),
                    Work.RenderModel("ContentSource/Ships/Draven/SM_DravenRaidSilhouette_Alpha.gltf"));
            }

            const std::string Spawn = AnchorEntity(Work, Prefab, Layout, "Spawn.Jake.HarlowOpening");
            const std::string Overboard = AnchorEntity(Work, Prefab, Layout, "Overboard");
            AnchorEntity(Work, Prefab, Layout, "Camera.BlackSails");
            AnchorEntity(Work, Prefab, Layout, "Helm");
            AnchorEntity(Work, Prefab, Layout, "Family.Gathering");
            const std::string Jake = AddJake(Work, Prefab, Work.World(Layout, "Spawn.Jake.HarlowOpening"));

            // Family: the three interactions gate the fleet (FamilyInteractionManifest "gate").
            const std::string ManifestPath = "ContentSource/Opening/FamilyInteractionManifest.json";
            const JsonValue* Family = Work.Json(ManifestPath);
            const JsonValue* Actors = Family ? Family->Find("actors") : nullptr;
            JsonValue FamilyRefs = JsonArray();
            std::set<std::string> Required = {"character.marc", "character.denise", "character.ethan"};
            if (!Actors || !Actors->IsArray())
            {
                Work.Error(ManifestPath + ": actors missing");
            }
            else
            {
                for (const JsonValue& Actor : Actors->Items)
                {
                    const JsonValue* Id = Actor.Find("id");
                    const JsonValue* Anchor = Actor.Find("anchor");
                    if (!Id || !Anchor || !Required.erase(Id->Text))
                    {
                        Work.Error(ManifestPath + ": unexpected or duplicate family actor");
                        continue;
                    }
                    const std::string Name = "Family " + Id->Text.substr(std::string("character.").size());
                    const std::string Entity = Prefab.AddEntity(Name, Work.World(Layout, Anchor->Text));
                    AddCapsuleCollider(Prefab, Entity, FamilyFigureHeight, FamilyFigureRadius);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Figure(Name)));
                    AddGame(Prefab, Entity, StoryTriggerComponentTypeId, "StoryTriggerComponent",
                        StoryTrigger(StorySignal::FamilyInteraction, Id->Text, 0, true));
                    JsonValue Ref = JsonObject();
                    Ref.Members["CharacterId"] = JsonString(Id->Text);
                    Ref.Members["Entity"] = JsonString(Entity);
                    FamilyRefs.Items.push_back(std::move(Ref));
                }
            }
            for (const std::string& Missing : Required) Work.Error(ManifestPath + ": missing " + Missing);

            // "Check the manifest with your brother when you're done." - the fleet is sighted there.
            const std::string Crate = Prefab.AddEntity("Cargo Manifest", Work.World(Layout, "Interaction.Cargo.Manifest"));
            AddBoxCollider(Prefab, Crate, ManifestCrateSize, false, {0.0, 0.0, ManifestCrateSize.Z / 2.0});
            Prefab.AddComponent(Crate, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Prop("SM_Placeholder_Crate")));
            AddGame(Prefab, Crate, StoryTriggerComponentTypeId, "StoryTriggerComponent", StoryTrigger(StorySignal::FleetDetected, {}, 0, true));

            // Boarders: placed inactive, released by the director when boarding begins.
            JsonValue Boarders = JsonArray();
            for (const char* Anchor : BoarderAnchors)
            {
                std::string Suffix = Lower(std::string(Anchor).substr(std::string("Boarding.").size()));
                std::replace(Suffix.begin(), Suffix.end(), '.', '_');
                const std::string Entity = Prefab.AddEntity(std::string("Boarder ") + Anchor, Work.World(Layout, Anchor), {}, {}, false);
                AddCharacterPhysics(Prefab, Entity);
                Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent",
                    MeshComponent(Work.RenderModel("ContentSource/Characters/Boarders/SK_Boarder_Alpha.gltf", true, "SK_Boarder_Alpha_BindPose")));
                JsonValue Combatant = JsonObject();
                Combatant.Members["CombatantId"] = JsonString("enemy.boarder." + Suffix);
                Combatant.Members["DefeatEncounterId"] = JsonString(HarlowEncounter);
                AddGame(Prefab, Entity, CombatantComponentTypeId, "CombatantComponent", std::move(Combatant));
                JsonValue Brain = JsonObject();
                Brain.Members["Profile"] = JsonNumber(static_cast<int>(EnemyProfileKind::Boarder));
                AddGame(Prefab, Entity, EnemyBrainComponentTypeId, "EnemyBrainComponent", std::move(Brain));
                Boarders.Items.push_back(JsonString(Entity));
            }

            JsonValue Sequences;
            ReadPresentation(Work, Sequences);
            const std::string Director = Prefab.AddEntity("Opening Director", {});
            JsonValue DirectorFields = JsonObject();
            DirectorFields.Members["Sequences"] = std::move(Sequences);
            DirectorFields.Members["EncounterId"] = JsonString(HarlowEncounter);
            DirectorFields.Members["RequiredBoarders"] = JsonNumber(HarlowRequiredBoarders);
            DirectorFields.Members["Boarders"] = std::move(Boarders);
            DirectorFields.Members["Family"] = std::move(FamilyRefs);
            DirectorFields.Members["Player"] = JsonString(Jake);
            DirectorFields.Members["OverboardAnchor"] = JsonString(Overboard);
            AddGame(Prefab, Director, OpeningDirectorComponentTypeId, "OpeningDirectorComponent", std::move(DirectorFields));

            Work.Cover("Main.C01.01.HomeWater", "L_HarlowOpening", "Spawn.Jake.HarlowOpening (Arrival)",
                "StoryTrigger FamilyInteraction on Family marc, Family denise, Family ethan", "Spawn.Jake.HarlowOpening",
                "Main.C01.02.BlackSails in L_HarlowOpening");
            Work.Cover("Main.C01.02.BlackSails", "L_HarlowOpening", "StoryTrigger FleetDetected on Cargo Manifest",
                "Opening Director: three boarders defeated, Draven boards, TakingStarted", "Spawn.Jake.HarlowOpening",
                "Main.C01.03.TheTaking in L_HarlowOpening");
            Work.Cover("Main.C01.03.TheTaking", "L_HarlowOpening", "Opening Director TakingStarted",
                "Opening Director TakingPresentationComplete", "Spawn.Jake.HarlowOpening", "MapTransition -> L_DriftwoodBeach");
            JsonValue Transition = JsonObject();
            Transition.Members["MissionId"] = JsonString("Main.C01.03.TheTaking");
            Transition.Members["NextLevel"] = JsonString(std::string(Core::MissionCatalog::LevelFor("Main.C01.04.Undertow")));
            AddGame(Prefab, Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));

            JsonValue Spawns = JsonArray();
            Spawns.Items.push_back(SpawnPoint("Spawn.Jake.HarlowOpening", Spawn, Core::SpawnRule::Arrival));
            JsonValue SpawnFields = JsonObject();
            SpawnFields.Members["Player"] = JsonString(Jake);
            SpawnFields.Members["Spawns"] = std::move(Spawns);
            AddGame(Prefab, Director, PlayerSpawnComponentTypeId, "PlayerSpawnComponent", std::move(SpawnFields));
            return Prefab.Write();
        }

        std::string BuildDriftwood(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/DriftwoodBeach/DriftwoodBeach_GameplayLayout.json";
            const std::string Reef = "ContentSource/World/Moran/OuterReef/OuterReef_GameplayLayout.json";
            PrefabBuilder Prefab("L_DriftwoodBeach");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);

            const std::string Terrain = "ContentSource/World/Moran/DriftwoodBeach/SM_DriftwoodTerrain_Alpha.gltf";
            // Dressed terrain on the greybox heightfield; scatter keeps clear of the authored route.
            std::vector<std::pair<double, double>> KeepClear;
            if (const JsonValue* Root = Work.Json(Layout); Root && Root->Find("anchors"))
            {
                for (const std::string& Key : Root->Find("anchors")->Order)
                {
                    const Vec3d At = Work.World(Layout, Key);
                    KeepClear.emplace_back(At.X, At.Y);
                }
            }
            const std::string* TerrainSource = Work.Text(Terrain);
            const std::string Dressed = TerrainSource ? Work.Kit.DressTerrain("DriftwoodTerrain", *TerrainSource, KeepClear) : std::string();
            AddStaticMesh(Prefab, "Driftwood Terrain", {}, Dressed.empty() ? Work.GreyboxModel(Terrain) : Work.Model(Dressed));
            AddMeshCollider(Prefab, Prefab.AddEntity("Driftwood Terrain Collision", {}), Work.CollisionMesh(Terrain));
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, Terrain),
                {{"Harlow.Wreckage", 3.0, 2.2, 25.0, "SM_cargo_crate"}, {"Harlow.Wreckage", 4.2, 1.1, 70.0, "SM_oak_barrel"},
                    {"Harlow.Wreckage", -2.6, 3.0, 10.0, "SM_rope_coil"}, {"Journal.FamilyDebris", 1.8, 1.6, 40.0, "SM_cargo_crate"},
                    {"BrokenMast", -2.0, -1.6, 0.0, "SM_rope_coil"}, {"BrokenMast", 2.4, 1.8, 130.0, "SM_oak_barrel"}});
            AddStaticMesh(Prefab, "Harlow Wreckage", Work.World(Layout, "Harlow.Wreckage"),
                Work.RenderModel("ContentSource/World/Moran/DriftwoodBeach/SM_HarlowWreckage_Alpha.gltf"));
            AddStaticMesh(Prefab, "Outer Reef", {}, Work.RenderModel("ContentSource/World/Moran/OuterReef/SM_OuterReef_Alpha.gltf"));

            // Water volumes: the authored Outer Reef layout (Unreal hard-coded different values).
            const JsonValue* ReefLayout = Work.Json(Reef);
            const JsonValue* Volumes = ReefLayout ? ReefLayout->Find("volumes") : nullptr;
            if (!Volumes || !Volumes->IsArray() || Volumes->Items.empty())
            {
                Work.Error(Reef + ": volumes missing");
            }
            else
            {
                for (const JsonValue& Volume : Volumes->Items)
                {
                    const JsonValue* Id = Volume.Find("id");
                    const auto Vector = [&Work, &Reef, &Volume](const char* Key, Vec3d& Out)
                    {
                        const JsonValue* Value = Volume.Find(Key);
                        if (!Value || !Value->IsArray() || Value->Items.size() != 3 || !Value->Items[0].IsNumber() ||
                            !Value->Items[1].IsNumber() || !Value->Items[2].IsNumber())
                        {
                            Work.Error(Reef + ": volume " + Key + " must be [x,y,z]");
                            return false;
                        }
                        Out = {Value->Items[0].Number, Value->Items[1].Number, Value->Items[2].Number};
                        return true;
                    };
                    Vec3d Center, Extent, Current;
                    if (!Id || !Id->IsString() || !Vector("center", Center) || !Vector("extent", Extent) || !Vector("current", Current))
                    {
                        continue;
                    }
                    const Vec3d HalfSize = LayoutExtentToWorld(Extent);
                    const std::string Entity = Prefab.AddEntity("Water " + Id->Text, LayoutToWorld(Center));
                    AddBoxCollider(Prefab, Entity, {HalfSize.X * 2.0, HalfSize.Y * 2.0, HalfSize.Z * 2.0}, true);
                    JsonValue Water = JsonObject();
                    Water.Members["CurrentAcceleration"] = JsonVector(LayoutToWorld(Current));  // cm/s^2 -> m/s^2, mirrored
                    Water.Members["UseOceanSurface"] = JsonBool(true);
                    const JsonValue* Shallow = Volume.Find("shallowExit");
                    Water.Members["ShallowExit"] = JsonBool(Shallow && Shallow->Type == JsonValue::Kind::Bool && Shallow->Boolean);
                    Water.Members["HalfExtents"] = JsonVector(HalfSize);
                    AddGame(Prefab, Entity, WaterVolumeComponentTypeId, "WaterVolumeComponent", std::move(Water));
                    if (const JsonValue* Signal = Volume.Find("signal"))
                    {
                        if (Signal->Text == "EnteredWater")
                            AddGame(Prefab, Entity, StoryTriggerComponentTypeId, "StoryTriggerComponent", StoryTrigger(StorySignal::EnteredWater));
                        else if (Signal->Text == "ReachedOuterReef")
                            AddGame(Prefab, Entity, StoryTriggerComponentTypeId, "StoryTriggerComponent", StoryTrigger(StorySignal::ReachedOuterReef));
                        else
                            Work.Error(Reef + ": unknown volume signal " + Signal->Text);
                    }
                }
            }

            // Beach beats at the authored anchors (Unreal placed none, so Undertow could not finish).
            const std::string Recovery = AnchorEntity(Work, Prefab, Layout, "Spawn.Moran.DriftwoodBeach.Recovery");
            const std::string Beach = Prefab.AddEntity("Beat Driftwood Beach Reached", Work.World(Layout, "Spawn.Moran.DriftwoodBeach.Recovery"));
            AddBoxCollider(Prefab, Beach, BeatVolumeSize, true);
            AddGame(Prefab, Beach, StoryTriggerComponentTypeId, "StoryTriggerComponent",
                StoryTrigger(StorySignal::ReachedLocation, {}, static_cast<int>(Core::OpeningLocation::DriftwoodBeach)));
            const std::string Smoke = Prefab.AddEntity("Beat Camp Smoke Sighted", Work.World(Layout, "CampSmokeSightline"));
            AddBoxCollider(Prefab, Smoke, BeatVolumeSize, true);
            AddGame(Prefab, Smoke, StoryTriggerComponentTypeId, "StoryTriggerComponent", StoryTrigger(StorySignal::RecoveryComplete));
            const std::string Route = Prefab.AddEntity("Beat Route Driftwood Camp", Work.World(Layout, "Route.DriftwoodCamp"));
            AddBoxCollider(Prefab, Route, BeatVolumeSize, true);
            AddGame(Prefab, Route, StoryTriggerComponentTypeId, "StoryTriggerComponent",
                StoryTrigger(StorySignal::ReachedLocation, {}, static_cast<int>(Core::OpeningLocation::DriftwoodCamp)));
            for (const char* Key : {"OuterReef.WreckCue", "BrokenMast", "Journal.FamilyDebris"})
            {
                AnchorEntity(Work, Prefab, Layout, Key);
            }

            const std::string WaterEntry = AnchorEntity(Work, Prefab, Layout, "WaterEntry");
            const std::string Jake = AddJake(Work, Prefab, Work.World(Layout, "WaterEntry"));
            const std::string Director = Prefab.AddEntity("Moran Director", {});
            JsonValue Spawns = JsonArray();
            Spawns.Items.push_back(SpawnPoint("Spawn.Moran.DriftwoodBeach.Recovery", Recovery, Core::SpawnRule::Checkpoint));
            Spawns.Items.push_back(SpawnPoint("WaterEntry", WaterEntry, Core::SpawnRule::OpeningOverboard));
            Spawns.Items.push_back(SpawnPoint("Spawn.Moran.DriftwoodBeach.Recovery", Recovery, Core::SpawnRule::Arrival));
            JsonValue SpawnFields = JsonObject();
            SpawnFields.Members["Player"] = JsonString(Jake);
            SpawnFields.Members["Spawns"] = std::move(Spawns);
            AddGame(Prefab, Director, PlayerSpawnComponentTypeId, "PlayerSpawnComponent", std::move(SpawnFields));
            Work.Cover("Main.C01.04.Undertow", "L_DriftwoodBeach", "WaterEntry (OpeningOverboard)",
                "StoryTrigger RecoveryComplete (beach smoke)", "Spawn.Moran.DriftwoodBeach.Recovery",
                "Main.C02.01.ShatteredCoast; MapTransition -> L_DriftwoodCamp");
            JsonValue Transition = JsonObject();
            Transition.Members["Fact"] = JsonString("World.DriftwoodCampReached");
            Transition.Members["NextLevel"] = JsonString("L_DriftwoodCamp");
            AddGame(Prefab, Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));
            return Prefab.Write();
        }

        // ----------------------------------------------------------------------------- story (chapters 3-10)

        // PROVISIONAL greybox scaffolding sizes (ContentSource gives these a point, not a size).
        constexpr double ProvisionalPadSize = 4.0;         // walkable pad under an unsupported anchor
        constexpr double ProvisionalPathWidth = 3.0;       // walkable strip between consecutive anchors
        constexpr double ProvisionalPathDepth = 1.0;
        constexpr double ProvisionalStepRise = 0.25;       // stair rise when consecutive anchors differ in height
        constexpr double ProvisionalTileLength = 4.0;      // path tile length (one shared mesh)
        constexpr double MaxWalkLegMetres = 150.0;         // longer consecutive-anchor legs are sea crossings
        constexpr double SeaLevelTolerance = 0.5;          // anchors this close to z = 0 in seafaring missions are on the water
        constexpr double SupportTolerance = 0.5;           // an anchor stands on ground whose top is within this height
        constexpr double LocationTriggerHalfExtentCm[3] = {260.0, 260.0, 180.0};  // UE AMainStoryLocationTriggerActor
        constexpr double TriggerSinkMetres = 0.5;           // trigger boxes reach below the floor the anchor marks
        constexpr Vec3d EvidenceSize{0.8, 0.6, 0.5};
        constexpr Vec3d RouteMarkerSize{0.45, 0.45, 0.9};   // UE cylinder scale (0.45, 0.45, 0.9)
        constexpr Vec3d WarMarkerSize{0.6, 0.6, 0.9};       // UE cube scale (0.6, 0.6, 0.9)
        constexpr Vec3d HostileHullSize{12.0, 3.2, 1.8};    // UE AHostileNavalShip hull presentation
        constexpr double WeatherDeckHeight = 2.6;           // LaLiberacion_Layout decks.Weather (260 cm)

        struct Footprint
        {
            Vec3d Min;
            Vec3d Max;
            /** Walkable top surface height (metres, world). */
            double Top = 0.0;
        };

        std::string Slug(std::string Text)
        {
            for (char& Character : Text)
            {
                if (!std::isalnum(static_cast<unsigned char>(Character))) Character = '_';
            }
            return Text;
        }

        Vec3d World(const Core::LayoutPoint& Point)
        {
            return LayoutToWorld({Point[0], Point[1], Point[2]});
        }

        bool Supported(const std::vector<Footprint>& Ground, const Vec3d& Point)
        {
            for (const Footprint& Area : Ground)
            {
                if (Point.X >= Area.Min.X && Point.X <= Area.Max.X && Point.Y >= Area.Min.Y && Point.Y <= Area.Max.Y &&
                    Point.Z >= Area.Top - SupportTolerance && Point.Z <= Area.Top + SupportTolerance)
                {
                    return true;
                }
            }
            return false;
        }

        /** World-space bounds of a greybox glTF (source frame, metres) placed at a world position. */
        bool GltfFootprint(Session& Work, const std::string& SourceRelative, const Vec3d& At, Footprint& Out)
        {
            const JsonValue* Root = Work.Json(SourceRelative);
            const JsonValue* Accessors = Root ? Root->Find("accessors") : nullptr;
            const JsonValue* Meshes = Root ? Root->Find("meshes") : nullptr;
            if (!Accessors || !Meshes)
            {
                return false;
            }
            Vec3d Low{1e30, 1e30, 1e30};
            Vec3d High{-1e30, -1e30, -1e30};
            for (const JsonValue& Mesh : Meshes->Items)
            {
                const JsonValue* Primitives = Mesh.Find("primitives");
                if (!Primitives) continue;
                for (const JsonValue& Primitive : Primitives->Items)
                {
                    const JsonValue* Attributes = Primitive.Find("attributes");
                    const JsonValue* Position = Attributes ? Attributes->Find("POSITION") : nullptr;
                    if (!Position || !Position->IsNumber()) continue;
                    const auto Index = static_cast<std::size_t>(Position->Number);
                    if (Index >= Accessors->Items.size()) return false;
                    const JsonValue* Min = Accessors->Items[Index].Find("min");
                    const JsonValue* Max = Accessors->Items[Index].Find("max");
                    if (!Min || !Max || Min->Items.size() != 3 || Max->Items.size() != 3) return false;
                    // Source frame (Unreal axes, metres) to world: mirror Y.
                    Low = {std::min(Low.X, Min->Items[0].Number), std::min(Low.Y, -Max->Items[1].Number), std::min(Low.Z, Min->Items[2].Number)};
                    High = {std::max(High.X, Max->Items[0].Number), std::max(High.Y, -Min->Items[1].Number), std::max(High.Z, Max->Items[2].Number)};
                }
            }
            if (Low.X > High.X)
            {
                return false;
            }
            Out.Min = {At.X + Low.X, At.Y + Low.Y, At.Z + Low.Z};
            Out.Max = {At.X + High.X, At.Y + High.Y, At.Z + High.Z};
            Out.Top = At.Z;  // greybox set pieces stand on their anchor
            return true;
        }

        /** A solid PROVISIONAL or authored block whose top face is at TopZ (box glTF + box collider). */
        void AddBlock(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const Vec3d& TopCenter, const Vec3d& Size,
            const double YawDegrees, const bool Solid, const bool Land = false)
        {
            const std::string Entity = Prefab.AddEntity(Name, {TopCenter.X, TopCenter.Y, TopCenter.Z - Size.Z}, {0.0, 0.0, YawDegrees});
            // Placeholder boxes are authored in the source frame, where Y is mirrored: sizes are symmetric.
            const bool Provisional = Name.rfind("PROVISIONAL", 0) == 0;
            Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent",
                MeshComponent(Work.Model(Work.Kit.Block(Size.X, Size.Y, Size.Z, TopCenter.Z, Provisional, Land && Provisional))));
            if (Solid)
            {
                AddBoxCollider(Prefab, Entity, Size, false, {0.0, 0.0, Size.Z / 2.0});
            }
        }

        struct RouteAnchor
        {
            std::string Name;
            Vec3d At;
            /** On open water: no pad or path; a raft only when someone or something is authored there. */
            bool OnWater = false;
            bool NeedsRaft = false;
        };

        /**
         * PROVISIONAL ground for anchors the authored geometry leaves floating: 4 x 4 m pads, fixed 4 m
         * path tiles between consecutive land anchors (stepped at 25 cm rises, one shared mesh), and
         * rafts for people authored on open water. Legs over 150 m are sea crossings and get no path.
         */
        int AddProvisionalGround(Session& Work, PrefabBuilder& Prefab, const std::vector<RouteAnchor>& Route, const std::vector<Footprint>& Ground,
            const bool OnLand = false)
        {
            int Provisional = 0;
            const Vec3d Pad{ProvisionalPadSize, ProvisionalPadSize, ProvisionalPathDepth};
            std::vector<const RouteAnchor*> Land;
            for (const RouteAnchor& Anchor : Route)
            {
                if (Anchor.NeedsRaft)
                {
                    AddBlock(Work, Prefab, "PROVISIONAL Raft " + Anchor.Name, Anchor.At, Pad, 0.0, true);
                    ++Provisional;
                }
                if (Anchor.OnWater) continue;
                Land.push_back(&Anchor);
                if (!Supported(Ground, Anchor.At))
                {
                    AddBlock(Work, Prefab, "PROVISIONAL Pad " + Anchor.Name, Anchor.At, Pad, 0.0, true, OnLand);
                    ++Provisional;
                }
            }
            for (std::size_t Index = 1; Index < Land.size(); ++Index)
            {
                const Vec3d& From = Land[Index - 1]->At;
                const Vec3d& To = Land[Index]->At;
                const double Dx = To.X - From.X;
                const double Dy = To.Y - From.Y;
                const double Length = std::hypot(Dx, Dy);
                if (Length < ProvisionalPadSize || Length > MaxWalkLegMetres) continue;
                if (Supported(Ground, From) && Supported(Ground, To) && Supported(Ground, {(From.X + To.X) / 2.0, (From.Y + To.Y) / 2.0, (From.Z + To.Z) / 2.0}))
                {
                    continue; // authored geometry already carries this leg
                }
                const int Tiles = std::max(static_cast<int>(std::ceil(Length / ProvisionalTileLength)),
                    static_cast<int>(std::ceil(std::abs(To.Z - From.Z) / ProvisionalStepRise)));
                const double Yaw = std::atan2(Dy, Dx) * 180.0 / 3.14159265358979323846;
                const double Usable = std::max(0.0, Length - ProvisionalTileLength);
                for (int Tile = 0; Tile < Tiles; ++Tile)
                {
                    const double Along = ProvisionalTileLength / 2.0 + (Tiles > 1 ? Usable * Tile / (Tiles - 1) : Usable / 2.0);
                    const double T = Along / Length;
                    const Vec3d Center{From.X + Dx * T, From.Y + Dy * T, From.Z + (To.Z - From.Z) * (Tile + 0.5) / Tiles};
                    AddBlock(Work, Prefab, "PROVISIONAL Path " + Land[Index - 1]->Name + " to " + Land[Index]->Name + " " + std::to_string(Tile),
                        Center, {ProvisionalTileLength + 0.05, ProvisionalPathWidth, ProvisionalPathDepth}, Yaw, true, OnLand);
                    ++Provisional;
                }
            }
            return Provisional;
        }

        /**
         * Art ground under a land level: the route's anchors float over nothing in ContentSource.
         * A plate 25 m beyond the anchors, its top just under the lowest anchor, walkable; Rexa gets
         * a paved quay with the harbour on its west edge and a row of houses along each long side.
         */
        /** Biome of a story mission's region (ContentSource/Story regionId); false where the ground stays tiled. */
        bool BiomeFor(const std::string& RegionId, Art::Biome& Out)
        {
            const auto Starts = [&RegionId](const char* Prefix) { return RegionId.rfind(Prefix, 0) == 0; };
            if (Starts("Archipelago/ContestedHolding")) Out = Art::Biome::Moor;          // Highmoore
            else if (Starts("Rexa/BackRoutes")) Out = Art::Biome::Mire;
            else if (Starts("Moran/")) Out = Art::Biome::Grove;
            else if (Starts("Dream/")) Out = Art::Biome::Dream;
            else if (Starts("Rexa") || Starts("Archipelago") || Starts("OpenSea")) Out = Art::Biome::Tropical;
            else return false;                                                           // ship decks keep their tiles
            return true;
        }

        /**
         * Heightfield ground (Kit::Terrain) instead of tiles: the route on a flat corridor at its own heights,
         * country beyond, painted and planted by biome, walkable by its own mesh collider.
         */
        void AddTerrain(Session& Work, PrefabBuilder& Prefab, const std::vector<RouteAnchor>& Route, const std::vector<Footprint>& Ground,
            const Art::Biome Kind, const std::string& LevelName)
        {
            Art::TerrainSpec Spec;
            Spec.Name = LevelName;
            Spec.Kind = Kind;
            Spec.Seed = static_cast<std::uint32_t>(Art::HashString(LevelName));
            double X0 = 1e30, Y0 = 1e30, X1 = -1e30, Y1 = -1e30, Z0 = 1e30;
            std::vector<const RouteAnchor*> Land;
            for (const RouteAnchor& Anchor : Route)
            {
                if (Anchor.OnWater) continue;
                Land.push_back(&Anchor);
                X0 = std::min(X0, Anchor.At.X);
                Y0 = std::min(Y0, Anchor.At.Y);
                X1 = std::max(X1, Anchor.At.X);
                Y1 = std::max(Y1, Anchor.At.Y);
                Z0 = std::min(Z0, Anchor.At.Z);
                Spec.Route.push_back({Anchor.At.X, Anchor.At.Y, Anchor.At.Z, Anchor.At.X, Anchor.At.Y, Anchor.At.Z, ProvisionalPadSize / 2.0});
            }
            if (Land.empty()) return;
            for (std::size_t Index = 1; Index < Land.size(); ++Index)
            {
                const Vec3d& A = Land[Index - 1]->At;
                const Vec3d& B = Land[Index]->At;
                if (std::hypot(B.X - A.X, B.Y - A.Y) > MaxWalkLegMetres) continue;
                Spec.Route.push_back({A.X, A.Y, A.Z, B.X, B.Y, B.Z, ProvisionalPathWidth / 2.0});
            }
            for (const Footprint& F : Ground)
            {
                Spec.Keep.push_back({F.Min.X, F.Min.Y, F.Max.X, F.Max.Y, F.Top});
                X0 = std::min(X0, F.Min.X);
                Y0 = std::min(Y0, F.Min.Y);
                X1 = std::max(X1, F.Max.X);
                Y1 = std::max(Y1, F.Max.Y);
            }
            const double Margin = 60.0;
            Spec.X0 = std::floor((X0 - Margin) / 2.0) * 2.0;
            Spec.Y0 = std::floor((Y0 - Margin) / 2.0) * 2.0;
            Spec.X1 = std::ceil((X1 + Margin) / 2.0) * 2.0;
            Spec.Y1 = std::ceil((Y1 + Margin) / 2.0) * 2.0;
            Spec.BaseZ = Z0;
            const Art::TerrainArt Art = Work.Kit.Terrain(Spec);
            const std::string Terrain = Prefab.AddEntity("Terrain", {});
            Prefab.AddComponent(Terrain, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Art.Model)));
            AddMaterialOverride(Prefab, Terrain, Art.Material);  // scanned layers (DarkArisenTerrain)
            if (!Art.Ponds.empty())
            {
                const std::string Ponds = Prefab.AddEntity("Ponds", {});
                Prefab.AddComponent(Ponds, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Art.Ponds)));
            }
            AddMeshCollider(Prefab, Terrain, Work.ArtCollision("Assets/Art/Collision/SM_Art_Terrain_" + LevelName + "_Collision.gltf", Art.CollisionGltf));
            for (const Art::PlantPart& Part : Art.Cover)
            {
                const std::string Cover = Prefab.AddEntity("Ground Cover " + Stem(Part.Model), {});
                Prefab.AddComponent(Cover, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Part.Model)));
                AddMaterialOverride(Prefab, Cover, Part.Material);
            }
            int Index = 0;
            for (const Art::Planting& P : Art.Plants)
            {
                ++Index;
                for (const Art::PlantPart& Part : P.Parts)
                {
                    const std::string Plant = Prefab.AddEntity("Plant " + std::to_string(Index) + " " + Stem(Part.Model), {P.X, P.Y, P.Z}, {0.0, 0.0, P.Yaw});
                    Prefab.SetUniformScale(Plant, std::floor(P.Scale * 100.0 + 0.5) / 100.0);
                    Prefab.AddComponent(Plant, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Part.Model)));
                    if (!Part.Material.empty()) AddMaterialOverride(Prefab, Plant, Part.Material);  // wind (DarkArisenFoliage)
                }
            }
        }

        /** True when segments AB and CD cross (2D, X/Y). */
        bool Crosses(const Vec3d& A, const Vec3d& B, const Vec3d& C, const Vec3d& D)
        {
            const auto Side = [](const Vec3d& P, const Vec3d& Q, const Vec3d& R) { return (Q.X - P.X) * (R.Y - P.Y) - (Q.Y - P.Y) * (R.X - P.X); };
            const double D1 = Side(C, D, A), D2 = Side(C, D, B), D3 = Side(A, B, C), D4 = Side(A, B, D);
            return ((D1 > 0) != (D2 > 0)) && ((D3 > 0) != (D4 > 0));
        }

        /**
         * A named story box on a terrain level, dressed by what its name says (Kit::Authored); walls stay off
         * the edges the route crosses or touches. The walkable top keeps the authored box collider.
         */
        void AddStoryBox(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const Vec3d& At, const Vec3d& Size, const Art::Biome Kind,
            const std::vector<RouteAnchor>& Route)
        {
            const double X0 = At.X - Size.X / 2.0, X1 = At.X + Size.X / 2.0, Y0 = At.Y - Size.Y / 2.0, Y1 = At.Y + Size.Y / 2.0;
            const Vec3d Corner[4] = {{X0, Y0, 0.0}, {X1, Y0, 0.0}, {X1, Y1, 0.0}, {X0, Y1, 0.0}};
            const unsigned Bits[4] = {4u, 2u, 8u, 1u};  // edges -Y, +X, +Y, -X (counter-clockwise from Corner[0])
            unsigned Open = 0;
            std::vector<const RouteAnchor*> Land;
            for (const RouteAnchor& Anchor : Route)
            {
                if (!Anchor.OnWater) Land.push_back(&Anchor);
            }
            for (std::size_t K = 0; K < 4; ++K)
            {
                const Vec3d& C = Corner[K];
                const Vec3d& D = Corner[(K + 1) % 4];
                for (std::size_t Index = 0; Index < Land.size(); ++Index)
                {
                    const Vec3d& P = Land[Index]->At;
                    // an anchor close to the edge (inside or out) needs it open
                    const double Ex = D.X - C.X, Ey = D.Y - C.Y, L2 = Ex * Ex + Ey * Ey;
                    const double T = std::clamp(((P.X - C.X) * Ex + (P.Y - C.Y) * Ey) / L2, 0.0, 1.0);
                    if (std::hypot(C.X + Ex * T - P.X, C.Y + Ey * T - P.Y) < 2.5) Open |= Bits[K];
                    if (Index == 0) continue;
                    const Vec3d& Q = Land[Index - 1]->At;
                    if (std::hypot(P.X - Q.X, P.Y - Q.Y) <= MaxWalkLegMetres && Crosses(Q, P, C, D)) Open |= Bits[K];
                }
            }
            const std::string Entity = Prefab.AddEntity("Geometry " + Name, {At.X, At.Y, At.Z - Size.Z});
            Art::AuthoredSpec Spec;
            Spec.Name = Name;
            Spec.SizeX = Size.X;
            Spec.SizeY = Size.Y;
            Spec.SizeZ = Size.Z;
            Spec.Kind = Kind;
            Spec.Open = Open;
            Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Work.Kit.Authored(Spec))));
            int PropIndex = 0;
            for (const Art::PropPlacement& P : Art::Kit::AuthoredProps(Spec))
            {
                const std::string Prop = Prefab.AddEntity("Prop " + Name + " " + std::to_string(++PropIndex) + " " + Stem(P.Model),
                    {At.X + P.X, At.Y + P.Y, At.Z - Size.Z + P.Z}, {0.0, 0.0, P.Yaw});
                Prefab.AddComponent(Prop, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(P.Model)));
            }
            AddBoxCollider(Prefab, Entity, Size, false, {0.0, 0.0, Size.Z / 2.0});
        }

        void AddLandGround(Session& Work, PrefabBuilder& Prefab, const std::vector<RouteAnchor>& Route, const bool Harbor)
        {
            if (Route.empty()) return;
            Vec3d Low{1e30, 1e30, 1e30}, High{-1e30, -1e30, -1e30};
            for (const RouteAnchor& Anchor : Route)
            {
                Low = {std::min(Low.X, Anchor.At.X), std::min(Low.Y, Anchor.At.Y), std::min(Low.Z, Anchor.At.Z)};
                High = {std::max(High.X, Anchor.At.X), std::max(High.Y, Anchor.At.Y), std::max(High.Z, Anchor.At.Z)};
            }
            const double Margin = 25.0;
            const double West = Harbor ? Low.X - 3.0 : Low.X - Margin;
            const double SizeX = High.X + Margin - West;
            const double SizeY = High.Y - Low.Y + 2.0 * Margin;
            const double Tile = Art::Kit::GroundTileSize;
            const int TilesX = static_cast<int>(std::ceil(SizeX / Tile)), TilesY = static_cast<int>(std::ceil(SizeY / Tile));
            const double South = (Low.Y + High.Y) / 2.0 - TilesY * Tile / 2.0;
            const double Z = Low.Z - 0.02;
            const ModelRef TileModel = Work.Model(Work.Kit.GroundTile(Harbor ? "paving" : "earth"));
            for (int J = 0; J < TilesY; ++J)
            {
                for (int I = 0; I < TilesX; ++I)
                {
                    AddStaticMesh(Prefab, "Ground Tile " + std::to_string(I) + "_" + std::to_string(J),
                        {West + (I + 0.5) * Tile, South + (J + 0.5) * Tile, Z}, TileModel);
                }
            }
            const Vec3d Centre{West + TilesX * Tile / 2.0, South + TilesY * Tile / 2.0, Z};
            const std::string Ground = Prefab.AddEntity("Ground Collision", Centre);
            AddBoxCollider(Prefab, Ground, {TilesX * Tile, TilesY * Tile, 0.5}, false, {0.0, 0.0, -0.25});
            const auto Clear = [&Route](const double X, const double Y, const double Distance)
            {
                for (const RouteAnchor& Anchor : Route)
                {
                    const double Dx = Anchor.At.X - X, Dy = Anchor.At.Y - Y;
                    if (Dx * Dx + Dy * Dy < Distance * Distance) return false;
                }
                return true;
            };
            int Dressing = 0;
            const auto Prop = [&](const char* Stem, const double X, const double Y, const double Yaw)
            {
                AddProp(Work, Prefab, "Dressing " + std::to_string(++Dressing) + " " + Stem, Stem, {X, Y, Z}, Yaw);
            };
            if (Harbor)
            {
                // Working quay: cranes, cargo, rope and nets along the edge, lanterns at the water.
                const double North = South + TilesY * Tile;
                int Step = 0;
                for (double Y = South + 5.0; Y < North - 5.0; Y += 9.0, ++Step)
                {
                    const double X = West + 2.4;
                    if (Step % 2 == 0 && Clear(West + 0.9, Y, 3.0)) Prop("L_harbor_lantern", West + 0.9, Y, 0.0);
                    if (!Clear(X, Y, 6.0)) continue;
                    switch (Step % 6)
                    {
                    case 0: Prop("SM_dock_crane", West + 1.9, Y, 90.0); break;
                    case 1: Prop("SM_cargo_crate", X, Y - 0.6, 8.0); Prop("SM_cargo_crate", X + 0.2, Y + 0.5, -12.0); Prop("SM_oak_barrel", X + 1.2, Y, 0.0); break;
                    case 2: Prop("SM_oak_barrel", X, Y - 0.5, 0.0); Prop("SM_oak_barrel", X + 0.1, Y + 0.45, 40.0); Prop("SM_black_powder_keg", X + 1.1, Y, 0.0); break;
                    case 3: Prop("SM_rope_coil", X, Y, 0.0); Prop("SM_anchor", X + 1.2, Y + 0.3, 75.0); break;
                    case 4: Prop("SM_fishing_net", X + 0.4, Y, 90.0); Prop("SM_cargo_crate", X + 1.4, Y + 0.8, 30.0); break;
                    default: Prop("SM_cannonball_stack", X, Y, 0.0); Prop("SM_black_powder_keg", X + 1.0, Y - 0.4, 0.0); break;
                    }
                }
                // Market stalls in front of the house rows.
                for (double X = West + 14.0; X < West + TilesX * Tile - 10.0; X += 18.0)
                {
                    if (Clear(X, Low.Y - 9.8, 6.0)) Prop("SM_market_stall", X, Low.Y - 9.8, 0.0);
                    if (Clear(X + 9.0, High.Y + 9.8, 6.0)) Prop("SM_market_stall", X + 9.0, High.Y + 9.8, 180.0);
                }
            }
            else
            {
                // Garrison ground: shot, powder and arms beside every other anchor on the flat.
                static constexpr const char* Garrison[][2] = {{"SM_cannonball_stack", "SM_black_powder_keg"}, {"SM_weapon_rack", "SM_cargo_crate"},
                    {"SM_oak_barrel", "SM_black_powder_keg"}, {"SM_cargo_crate", "SM_rope_coil"}};
                int Index = 0;
                for (const RouteAnchor& Anchor : Route)
                {
                    if (Anchor.OnWater || std::abs(Anchor.At.Z - Z) > 0.4 || (Index++ % 2)) continue;
                    const double Angle = 1.17 * Index;  // radians, a fixed stagger
                    const double X = Anchor.At.X + 4.0 * Art::Cos(Angle), Y = Anchor.At.Y + 4.0 * Art::Sin(Angle);
                    if (!Clear(X, Y, 3.5)) continue;
                    const auto& Pair = Garrison[(Index / 2) % 4];
                    Prop(Pair[0], X, Y, 57.0 * Index);
                    Prop(Pair[1], X + 1.1 * Art::Cos(Angle + 1.57), Y + 1.1 * Art::Sin(Angle + 1.57), 23.0 * Index);
                }
            }
            if (Harbor)
            {
                AddStaticMesh(Prefab, "Rexa Quay Edge", {West, Centre.Y, Z}, Work.Model(Work.Kit.HarborEdge(TilesY * Tile)));
                for (const double Side : {-1.0, 1.0})
                {
                    // a street's width beyond the route: the harbour quarter closes in around the player
                    const Vec3d At{Centre.X, Side < 0 ? Low.Y - 15.0 : High.Y + 15.0, Z};
                    const std::string Row = Prefab.AddEntity(Side < 0 ? "Rexa Houses South" : "Rexa Houses North", At);
                    Prefab.AddComponent(Row, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(Work.Kit.TownRow(TilesX * Tile - 12.0, Side < 0))));
                    AddBoxCollider(Prefab, Row, {TilesX * Tile - 12.0, 6.0, 8.0}, false, {0.0, 0.0, 4.0});
                }
            }
        }

        void AddStoryActorComponent(PrefabBuilder& Prefab, const std::string& Entity, const Core::StoryActorSpec& Actor)
        {
            JsonValue Fields = JsonObject();
            const auto Text = [&Fields](const char* Key, const std::string& Value)
            {
                if (!Value.empty()) Fields.Members[Key] = JsonString(Value);
            };
            Fields.Members["Kind"] = JsonNumber(static_cast<int>(Actor.Kind));
            Text("MissionId", Actor.MissionId);
            Text("CheckpointId", Actor.CheckpointId);
            Text("SpawnId", Actor.SpawnId);
            switch (Actor.Kind)
            {
            case Core::StoryActorKind::LocationTrigger:
                Fields.Members["Action"] = JsonNumber(static_cast<int>(Actor.Action));
                break;
            case Core::StoryActorKind::Contact:
                Text("ContactId", Actor.ContactId);
                Text("DialogueId", Actor.DialogueId);
                Text("DisplayName", Actor.DisplayName);
                Text("Text", Actor.Text);
                if (Actor.CompletesMission) Fields.Members["CompletesMission"] = JsonBool(true);
                break;
            case Core::StoryActorKind::Evidence:
                Text("Title", Actor.Title);
                Text("Body", Actor.Body);
                Text("WorldFactOnRead", Actor.WorldFactOnRead);
                Text("RequiredBossId", Actor.RequiredBossId);
                if (Actor.CompletesMission) Fields.Members["CompletesMission"] = JsonBool(true);
                break;
            case Core::StoryActorKind::RouteResolution:
                Text("OutcomeKey", Actor.OutcomeKey);
                Text("OutcomeValue", Actor.OutcomeValue);
                Text("Label", Actor.Label);
                break;
            case Core::StoryActorKind::WarAction:
                if (Actor.IsHoldingClaim())
                {
                    Text("HoldingId", Actor.HoldingId);
                    Fields.Members["CompletesMission"] = JsonBool(Actor.CompletesMission);
                    break;
                }
                Text("RegionId", Actor.RegionId);
                Fields.Members["InitialController"] = JsonNumber(static_cast<int>(Actor.InitialController));
                Fields.Members["Verb"] = JsonNumber(static_cast<int>(Actor.Verb));
                Fields.Members["TargetFaction"] = JsonNumber(static_cast<int>(Actor.TargetFaction));
                Fields.Members["ControlDelta"] = JsonNumber(Actor.ControlDelta);
                Fields.Members["LiberationDelta"] = JsonNumber(Actor.LiberationDelta);
                Fields.Members["CrimsonDelta"] = JsonNumber(Actor.CrimsonDelta);
                Text("OutcomeKey", Actor.OutcomeKey);
                Text("OutcomeValue", Actor.OutcomeValue);
                Text("Label", Actor.Label);
                break;
            case Core::StoryActorKind::NavalEncounterGate:
                Fields.Members["RequiredDefeats"] = JsonNumber(Actor.RequiredDefeats);
                Text("RequiredWorldFact", Actor.RequiredWorldFact);
                if (Actor.CompletionRadiusMetres > 0.0) Fields.Members["CompletionRadius"] = JsonNumber(Actor.CompletionRadiusMetres);
                break;
            default:
                break;
            }
            AddGame(Prefab, Entity, StoryActorComponentTypeId, "StoryActorComponent", std::move(Fields));
        }

        std::string Describe(const Core::StoryActorSpec& Actor)
        {
            std::string Text = std::string(Core::ToString(Actor.Kind)) + " " + Actor.Name;
            if (Actor.Kind == Core::StoryActorKind::HolderBoss) Text += " (" + Actor.BossId + " defeated)";
            if (Actor.Kind == Core::StoryActorKind::NavalEncounterGate)
                Text += " (" + std::to_string(Actor.RequiredDefeats) + " hostile ship(s) sunk)";
            return Text;
        }

        std::string BuildStoryMission(Session& Work, const Core::StoryMissionContract& Contract)
        {
            PrefabBuilder Prefab(Contract.MapId);
            const bool Rexa = Contract.MapId.rfind("L_Rexa", 0) == 0;
            AddEnvironment(Work, Prefab, Rexa ? RexaEvening : SunPreset{});
            const bool Naval = Contract.IsNaval();
            // A land contract whose route legs cross open water is sailed, not walked (no water fast travel).
            bool SeaCrossing = false;
            for (std::size_t Index = 1; Index < Contract.Anchors.size(); ++Index)
            {
                const Vec3d From = World(Contract.Anchors[Index - 1].second);
                const Vec3d To = World(Contract.Anchors[Index].second);
                SeaCrossing = SeaCrossing || std::hypot(To.X - From.X, To.Y - From.Y) > MaxWalkLegMetres;
            }
            const bool Seafaring = Naval || SeaCrossing;
            const bool HasPlayerShip = std::any_of(Contract.Actors.begin(), Contract.Actors.end(),
                [](const Core::StoryActorSpec& Actor) { return Actor.Kind == Core::StoryActorKind::PlayerShip; });
            if (Seafaring)
            {
                AddSea(Work, Prefab);
            }
            std::string ProvisionalNote;
            Art::Biome Kind = Art::Biome::Moor;
            const bool Terrain = !Seafaring && !Rexa && BiomeFor(Contract.RegionId, Kind);
            struct StoryBox
            {
                std::string Name;
                Vec3d At, Size;
            };
            std::vector<StoryBox> Dressed;  // terrain levels: dressed once the route is known

            // Authored geometry. Boxes are read with their top face on the anchor (the floor the
            // anchor marks); in naval missions they are sea zones and stay non-solid.
            std::vector<Footprint> Ground;
            for (const Core::StoryGeometrySpec& Geometry : Contract.Geometry)
            {
                const Core::LayoutPoint* Anchor = Contract.FindAnchor(Geometry.Anchor);
                if (!Anchor) continue;
                const Vec3d At = World(*Anchor);
                if (Geometry.IsBox())
                {
                    const Vec3d Size = LayoutExtentToWorld({Geometry.Size[0], Geometry.Size[1], Geometry.Size[2]});
                    if (Seafaring)
                    {
                        const std::string Zone = Prefab.AddEntity("Sea Zone " + Geometry.Name, At);
                        AddBoxCollider(Prefab, Zone, Size, true);
                        continue;
                    }
                    if (Terrain) Dressed.push_back({Geometry.Name, At, Size});
                    else AddBlock(Work, Prefab, "Geometry " + Geometry.Name, At, Size, 0.0, true);
                    Ground.push_back({{At.X - Size.X / 2.0, At.Y - Size.Y / 2.0, At.Z - Size.Z}, {At.X + Size.X / 2.0, At.Y + Size.Y / 2.0, At.Z}, At.Z});
                    continue;
                }
                const std::string AssetName = Geometry.ObjectPath.substr(Geometry.ObjectPath.find_last_of('.') + 1);
                const std::string Source = Work.FindContentGltf(AssetName);
                if (Source.empty()) continue;
                AddStaticMesh(Prefab, "Geometry " + Geometry.Name, At, Work.RenderModel(Source));
                AddMeshCollider(Prefab, Prefab.AddEntity("Geometry " + Geometry.Name + " Collision", At), Work.CollisionMesh(Source));
                Footprint Area;
                if (GltfFootprint(Work, Source, At, Area)) Ground.push_back(Area);
            }

            // PROVISIONAL ground: ContentSource leaves many anchors floating. Pads under every
            // unsupported land anchor and stepped strips between consecutive anchors (authored route
            // order) keep the space physically walkable until production geometry replaces them.
            std::set<std::string> ShipAnchors;
            for (const Core::StoryActorSpec& Actor : Contract.Actors)
            {
                if (Actor.Kind == Core::StoryActorKind::PlayerShip || Actor.Kind == Core::StoryActorKind::NavalEnemy ||
                    Actor.Kind == Core::StoryActorKind::NavalEncounterGate)
                {
                    ShipAnchors.insert(Actor.Anchor);
                }
            }
            std::set<std::string> PeopleAndObjects;
            for (const Core::StoryActorSpec& Actor : Contract.Actors)
            {
                if (Actor.Kind == Core::StoryActorKind::Contact || Actor.Kind == Core::StoryActorKind::Evidence ||
                    Actor.Kind == Core::StoryActorKind::EthanHarlow)
                {
                    PeopleAndObjects.insert(Actor.Anchor);
                }
            }
            std::vector<RouteAnchor> Route;
            for (const auto& [Name, Point] : Contract.Anchors)
            {
                const bool SeaLevel = Seafaring && (ShipAnchors.count(Name) || std::abs(Point[2]) / 100.0 < SeaLevelTolerance);
                Route.push_back({Name, World(Point), SeaLevel, SeaLevel && PeopleAndObjects.count(Name) && !ShipAnchors.count(Name)});
            }
            for (const StoryBox& Box : Dressed) AddStoryBox(Work, Prefab, Box.Name, Box.At, Box.Size, Kind, Route);
            AddProvisionalGround(Work, Prefab, Route, Ground, Terrain);
            if (Terrain) AddTerrain(Work, Prefab, Route, Ground, Kind, Contract.MapId);
            else if (!Seafaring) AddLandGround(Work, Prefab, Route, Rexa);

            // Anchors as entities: spawn points and the travel exit use them.
            std::map<std::string, std::string> AnchorEntities;
            for (const auto& [Name, Point] : Contract.Anchors)
            {
                Vec3d At = World(Point);
                if (Seafaring && Name == Contract.EntryAnchor) At.Z += WeatherDeckHeight;  // Jake starts on the weather deck
                AnchorEntities[Name] = Prefab.AddEntity("Anchor " + Name, At);
            }

            const Core::LayoutPoint* Entry = Contract.FindAnchor(Contract.EntryAnchor);
            Vec3d JakeAt = Entry ? World(*Entry) : Vec3d{};
            if (Seafaring) JakeAt.Z += WeatherDeckHeight;
            const std::string Jake = AddJake(Work, Prefab, JakeAt);
            if (SeaCrossing && !HasPlayerShip)
            {
                // PROVISIONAL: the contract routes Jake across open water but authors no ship.
                const std::string Mesh = "ContentSource/Ships/LaLiberacion/SM_LaLiberacion_Alpha.gltf";
                const std::string Ship = Prefab.AddEntity("PROVISIONAL La Liberacion", Entry ? World(*Entry) : Vec3d{});
                Prefab.AddComponent(Ship, "AZ::Render::EditorMeshComponent", MeshComponent(Work.RenderModel(Mesh)));
                AddMeshCollider(Prefab, Ship, Work.CollisionMesh(Mesh));
                AddGame(Prefab, Ship, ShipVoyageComponentTypeId, "ShipVoyageComponent");
                JsonValue Guns = JsonObject();
                Guns.Members["PlayerAligned"] = JsonBool(true);
                AddGame(Prefab, Ship, NavalCombatComponentTypeId, "NavalCombatComponent", std::move(Guns));
                ProvisionalNote = "PROVISIONAL ship: contract crosses open water without a PlayerShip";
            }

            std::vector<std::string> Completions;
            JsonValue Spawns = JsonArray();
            Spawns.Items.push_back(SpawnPoint(Contract.SpawnId, AnchorEntities[Contract.EntryAnchor], Core::SpawnRule::Arrival));
            Spawns.Items.push_back(SpawnPoint(Contract.SpawnId, AnchorEntities[Contract.EntryAnchor], Core::SpawnRule::Checkpoint));
            std::set<std::string> SpawnIds{Contract.SpawnId};

            for (const Core::StoryActorSpec& Actor : Contract.Actors)
            {
                const Core::LayoutPoint* Point = Contract.FindAnchor(Actor.Anchor);
                if (!Point) continue;
                const Vec3d At = World(*Point);
                if (SpawnIds.insert(Actor.SpawnId).second)
                {
                    Spawns.Items.push_back(SpawnPoint(Actor.SpawnId, AnchorEntities[Actor.Anchor], Core::SpawnRule::Checkpoint));
                }
                const std::string Name = Actor.Name;
                switch (Actor.Kind)
                {
                case Core::StoryActorKind::LocationTrigger:
                {
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    AddBoxCollider(Prefab, Entity,
                        LayoutExtentToWorld({LocationTriggerHalfExtentCm[0] * 2.0, LocationTriggerHalfExtentCm[1] * 2.0, LocationTriggerHalfExtentCm[2] * 2.0}),
                        true, {0.0, 0.0, LocationTriggerHalfExtentCm[2] / 100.0 - TriggerSinkMetres});
                    AddStoryActorComponent(Prefab, Entity, Actor);
                    break;
                }
                case Core::StoryActorKind::Contact:
                {
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Figure(Actor.ContactId.empty() ? Name : Actor.ContactId)));
                    AddCapsuleCollider(Prefab, Entity, FamilyFigureHeight, FamilyFigureRadius);
                    AddStoryActorComponent(Prefab, Entity, Actor);
                    break;
                }
                case Core::StoryActorKind::Evidence:
                case Core::StoryActorKind::RouteResolution:
                case Core::StoryActorKind::WarAction:
                {
                    const Vec3d Size = Actor.Kind == Core::StoryActorKind::Evidence ? EvidenceSize
                        : Actor.Kind == Core::StoryActorKind::RouteResolution    ? RouteMarkerSize
                                                                                  : WarMarkerSize;
                    const std::string Mesh = Actor.Kind == Core::StoryActorKind::Evidence ? "SM_Placeholder_Crate"
                        : Actor.Kind == Core::StoryActorKind::RouteResolution            ? "SM_Placeholder_RouteMarker"
                                                                                          : "SM_Placeholder_WarMarker";
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Prop(Mesh)));
                    AddBoxCollider(Prefab, Entity, Size, false, {0.0, 0.0, Size.Z / 2.0});
                    AddStoryActorComponent(Prefab, Entity, Actor);
                    break;
                }
                case Core::StoryActorKind::DuelingEnemy:
                case Core::StoryActorKind::HolderBoss:
                {
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    AddCharacterPhysics(Prefab, Entity);
                    const bool Boss = Actor.Kind == Core::StoryActorKind::HolderBoss;
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent",
                        MeshComponent(Boss ? Work.Figure(Actor.BossId)
                                           : Work.RenderModel("ContentSource/Characters/Boarders/SK_Boarder_Alpha.gltf", true, "SK_Boarder_Alpha_BindPose")));
                    JsonValue Combatant = JsonObject();
                    Combatant.Members["CombatantId"] = JsonString(Boss ? Actor.BossId : "enemy.duelist." + Lower(Slug(Name)));
                    AddGame(Prefab, Entity, CombatantComponentTypeId, "CombatantComponent", std::move(Combatant));
                    JsonValue Brain = JsonObject();
                    EnemyProfileKind Profile = EnemyProfileKind::Boarder;
                    if (Boss)
                    {
                        Profile = Actor.BossId == "boss.dream_ethan"   ? EnemyProfileKind::DreamEthan
                            : Actor.BossId == "boss.draven_voss" ? EnemyProfileKind::DravenVoss
                                                                 : EnemyProfileKind::Holder;
                        if (Profile == EnemyProfileKind::Holder)
                        {
                            Brain.Members["HolderBossId"] = JsonString(Actor.BossId);
                            Brain.Members["HolderMissionId"] = JsonString(Actor.MissionId);
                        }
                        Brain.Members["OverrideResolution"] = JsonBool(true);
                        Brain.Members["OutcomeKey"] = JsonString(Actor.OutcomeKey);
                        Brain.Members["OutcomeValue"] = JsonString(Actor.OutcomeValue);
                        Brain.Members["CompleteMissionOnDefeat"] = JsonBool(Actor.CompletesMissionOnDefeat);
                    }
                    Brain.Members["Profile"] = JsonNumber(static_cast<int>(Profile));
                    AddGame(Prefab, Entity, EnemyBrainComponentTypeId, "EnemyBrainComponent", std::move(Brain));
                    break;
                }
                case Core::StoryActorKind::EthanHarlow:
                {
                    // Real Ethan: present and interactable through his Contact, never a combatant.
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Figure("ethan")));
                    AddCapsuleCollider(Prefab, Entity, FamilyFigureHeight, FamilyFigureRadius);
                    break;
                }
                case Core::StoryActorKind::PlayerShip:
                {
                    const std::string Mesh = "ContentSource/Ships/LaLiberacion/SM_LaLiberacion_Alpha.gltf";
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.RenderModel(Mesh)));
                    AddMeshCollider(Prefab, Entity, Work.CollisionMesh(Mesh));
                    AddGame(Prefab, Entity, ShipVoyageComponentTypeId, "ShipVoyageComponent");
                    JsonValue Guns = JsonObject();
                    Guns.Members["PlayerAligned"] = JsonBool(true);
                    AddGame(Prefab, Entity, NavalCombatComponentTypeId, "NavalCombatComponent", std::move(Guns));
                    break;
                }
                case Core::StoryActorKind::NavalEnemy:
                {
                    const std::string Entity = Prefab.AddEntity(Name, At);
                    Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Prop("SM_Placeholder_HostileHull")));
                    AddBoxCollider(Prefab, Entity, HostileHullSize, false, {0.0, 0.0, HostileHullSize.Z / 2.0});
                    AddGame(Prefab, Entity, NavalCombatComponentTypeId, "NavalCombatComponent");
                    break;
                }
                case Core::StoryActorKind::NavalEncounterGate:
                {
                    AddStoryActorComponent(Prefab, Prefab.AddEntity(Name, At), Actor);
                    break;
                }
                }
                const bool CompletesHere = (Actor.Kind == Core::StoryActorKind::LocationTrigger && Actor.Action == Core::LocationAction::CompleteMission) ||
                    ((Actor.Kind == Core::StoryActorKind::Evidence || Actor.Kind == Core::StoryActorKind::Contact) && Actor.CompletesMission) ||
                    Actor.Kind == Core::StoryActorKind::RouteResolution ||
                    (Actor.Kind == Core::StoryActorKind::WarAction && (!Actor.IsHoldingClaim() || Actor.CompletesMission)) ||
                    (Actor.Kind == Core::StoryActorKind::HolderBoss && Actor.CompletesMissionOnDefeat) ||
                    Actor.Kind == Core::StoryActorKind::NavalEncounterGate;
                if (CompletesHere) Completions.push_back(Describe(Actor));
            }

            const bool Final = Contract.NextMission.empty();
            const std::string NextLevel = Final ? "L_Credits" : std::string(Core::MissionCatalog::LevelFor(Contract.NextMission));
            const std::string Director = Prefab.AddEntity("Story Director", {});
            JsonValue SpawnFields = JsonObject();
            SpawnFields.Members["Player"] = JsonString(Jake);
            SpawnFields.Members["Spawns"] = std::move(Spawns);
            AddGame(Prefab, Director, PlayerSpawnComponentTypeId, "PlayerSpawnComponent", std::move(SpawnFields));
            JsonValue Transition = JsonObject();
            Transition.Members["MissionId"] = JsonString(Contract.MissionId);
            Transition.Members["NextLevel"] = JsonString(NextLevel);
            AddGame(Prefab, Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));

            std::string Completion;
            for (const std::string& Item : Completions) Completion += (Completion.empty() ? "" : " | ") + Item;
            if (!ProvisionalNote.empty()) Completion += " [" + ProvisionalNote + "]";
            Work.Cover(Contract.MissionId, Contract.MapId, Contract.EntryAnchor + " (" + Contract.SpawnId + ")", Completion,
                Contract.CheckpointId, Final ? "Credits (L_Credits)" : Contract.NextMission + " in " + NextLevel);
            return Prefab.Write();
        }

        /** L_Credits: factual roll from CreditsAuthority.json (O3DE technology list), return to the front end. */
        std::string BuildCredits(Session& Work)
        {
            const std::string ContractPath = "ContentSource/Presentation/Credits/L_Credits.contract.json";
            const std::string AuthorityPath = "ContentSource/Story/Credits/CreditsAuthority.json";
            const JsonValue* Contract = Work.Json(ContractPath);
            const JsonValue* Authority = Work.Json(AuthorityPath);
            if (!Contract || !Authority) return {};
            const JsonValue* Title = Authority->Find("title");
            const JsonValue* ByEngine = Authority->Find("verifiedTechnologyByEngine");
            const JsonValue* Technology = ByEngine ? ByEngine->Find("O3DE") : nullptr;
            const JsonValue* Provenance = Authority->Find("generatedSourceProvenance");
            const JsonValue* Input = Contract->Find("input");
            const JsonValue* Skip = Input ? Input->Find("allowSkipAfterSeconds") : nullptr;
            const JsonValue* Map = Contract->Find("mapId");
            if (!Title || !Title->IsString() || !Technology || !Technology->IsArray() || Technology->Items.empty() || !Provenance ||
                !Provenance->IsArray() || !Skip || !Skip->IsNumber() || !Map || Map->Text != "L_Credits")
            {
                Work.Error(AuthorityPath + " / " + ContractPath + ": title, verifiedTechnologyByEngine.O3DE, generatedSourceProvenance, "
                    "input.allowSkipAfterSeconds and mapId L_Credits are required");
                return {};
            }
            std::string Roll = Title->Text + "\n\nVERIFIED TECHNOLOGY\n";
            for (const JsonValue& Item : Technology->Items) Roll += Item.Text + "\n";
            Roll += "\nSOURCE PROVENANCE\n";
            for (const JsonValue& Item : Provenance->Items) Roll += Item.Text + "\n";
            Roll += "\nThank you for playing.\n";

            PrefabBuilder Prefab("L_Credits");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);  // "quiet open sea after dawn"
            const std::string Credits = Prefab.AddEntity("Credits Roll", {});
            JsonValue Fields = JsonObject();
            Fields.Members["RollText"] = JsonString(Roll);
            Fields.Members["AllowSkipAfterSeconds"] = JsonNumber(Skip->Number);
            AddGame(Prefab, Credits, CreditsComponentTypeId, "CreditsComponent", std::move(Fields));
            return Prefab.Write();
        }

        /**
         * L_FrontEnd: the level the launcher opens first (autoexec.cfg) and the credits return to
         * (the Unreal L_AlphaStartup). The quiet sea behind the main menu; the menu itself is the
         * FrontEndSystemComponent's, opened by MainMenuComponent while this level is loaded.
         */
        std::string BuildFrontEnd(Session& Work)
        {
            PrefabBuilder Prefab("L_FrontEnd");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);
            const std::string Menu = Prefab.AddEntity("Main Menu", {});
            AddGame(Prefab, Menu, MainMenuComponentTypeId, "MainMenuComponent", JsonObject());
            return Prefab.Write();
        }

        /**
         * The open world: the archipelago (ContentSource/World/Archipelago.json) streamed around Jake by
         * WorldStreamerComponent, drawn by WorldRendererComponent and walked on through WorldColliderComponent, the coarse 32 m mesh always resident as the
         * horizon, the ocean everywhere. Its terrain, plantings and catalog come from DarkArisenO3DE world-build on
         * the build host (Assets/World, not committed). Jake starts on the shore by Rexa Harbor.
         */
        std::string BuildWorld(Session& Work)
        {
            PrefabBuilder Prefab("L_World");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);
            const std::string Horizon = Prefab.AddEntity("World Horizon", {});
            Prefab.AddComponent(Horizon, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model("Assets/World/SM_World_Coarse.gltf")));
            AddMaterialOverride(Prefab, Horizon, "Assets/World/Materials/M_World_tropical.material");

            Art::ArchipelagoSpec World;
            std::string Problem;
            const std::string* Source = Work.Text("ContentSource/World/Archipelago.json");
            if (!Source || !Art::ReadArchipelago(*Source, World, Problem))
            {
                Work.Error("ContentSource/World/Archipelago.json: " + Problem);
                return Prefab.Write();
            }
            // Jake arrives at La Esperanza's berth on the Harbor quay (region_02_rexa_city.md 2.1; layout.md R-12), whose
            // terrace is levelled to 1.6 m (R-01): he stands on whichever is higher, the quay or the natural ground
            constexpr double StartX = 5262.0, StartY = 5258.0, QuayGround = 1.6;
            const double Ground = std::max(Art::ArchipelagoHeight(World, StartX, StartY, nullptr), QuayGround);
            const std::string Jake = AddJake(Work, Prefab, {StartX, StartY, std::floor(Ground * 100.0 + 0.5) / 100.0 + 0.5});

            const std::string Streamer = Prefab.AddEntity("World Streamer", {});
            JsonValue Follow = JsonObject();
            Follow.Members["Follow"] = JsonString(Jake);
            AddGame(Prefab, Streamer, WorldStreamerComponentTypeId, "WorldStreamerComponent", std::move(Follow));
            AddGame(Prefab, Streamer, WorldRendererComponentTypeId, "WorldRendererComponent");
            AddGame(Prefab, Streamer, WorldColliderComponentTypeId, "WorldColliderComponent");
            return Prefab.Write();
        }

        // ----------------------------------------------------------------------------- Chapter 2: Moran to Rexa

        // PROVISIONAL authoring defaults for Chapter 2 beats (the layouts give points, not sizes).
        constexpr Vec3d InteractMarkerSize{1.0, 1.0, 1.0};
        constexpr Vec3d HarborExitVolume{10.0, 40.0, 12.0};     // band across the harbor mouth La Liberacion sails through
        constexpr Vec3d ShipArrivalVolume{120.0, 120.0, 20.0};  // Rexa approach, reached under sail

        std::vector<std::pair<std::string, Vec3d>> LayoutAnchors(Session& Work, const std::string& Layout)
        {
            std::vector<std::pair<std::string, Vec3d>> Out;
            const JsonValue* Root = Work.Json(Layout);
            const JsonValue* Anchors = Root ? Root->Find("anchors") : nullptr;
            if (!Anchors || !Anchors->IsObject() || Anchors->Order.empty())
            {
                Work.Error(Layout + ": anchors missing");
                return Out;
            }
            for (const std::string& Key : Anchors->Order) Out.emplace_back(Key, Work.World(Layout, Key));
            return Out;
        }

        /** Greybox set piece at the origin with collision; its footprint carries the walkable ground. */
        std::vector<Footprint> AddSetPiece(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const std::string& Mesh)
        {
            AddStaticMesh(Prefab, Name, {}, Work.RenderModel(Mesh));
            AddMeshCollider(Prefab, Prefab.AddEntity(Name + " Collision", {}), Work.CollisionMesh(Mesh));
            std::vector<Footprint> Ground;
            Footprint Area;
            if (GltfFootprint(Work, Mesh, {}, Area)) Ground.push_back(Area);
            return Ground;
        }

        /** A person to talk to (placeholder figure, capsule for the 1.4 m interact query). */
        std::string AddPerson(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const Vec3d& At)
        {
            const std::string Entity = Prefab.AddEntity(Name, At);
            Prefab.AddComponent(Entity, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Figure(Name)));
            AddCapsuleCollider(Prefab, Entity, FamilyFigureHeight, FamilyFigureRadius);
            return Entity;
        }

        /** Something to use at an authored anchor: an invisible solid 1 m block the interact query finds. */
        std::string AddInteraction(PrefabBuilder& Prefab, const std::string& Name, const Vec3d& At)
        {
            const std::string Entity = Prefab.AddEntity(Name, At);
            AddBoxCollider(Prefab, Entity, InteractMarkerSize, false, {0.0, 0.0, InteractMarkerSize.Z / 2.0});
            return Entity;
        }

        void AddSignal(PrefabBuilder& Prefab, const std::string& Entity, const StorySignal Signal, const std::string& Argument = {},
            const int IntegerArgument = 0, const bool RequiresInteract = true, const bool OneShot = true)
        {
            JsonValue Fields = StoryTrigger(Signal, Argument, IntegerArgument, RequiresInteract);
            Fields.Members["OneShot"] = JsonBool(OneShot);
            AddGame(Prefab, Entity, StoryTriggerComponentTypeId, "StoryTriggerComponent", std::move(Fields));
        }

        /** Walking into the next area of the one-way Moran route, then travelling there. */
        void AddRouteExit(Session& Work, PrefabBuilder& Prefab, const std::string& Layout, const std::string& Anchor,
            const Core::OpeningLocation Next, const std::string& Fact, const std::string& NextLevel, const std::string& Director)
        {
            const std::string Route = Prefab.AddEntity("Beat " + Anchor, Work.World(Layout, Anchor));
            AddBoxCollider(Prefab, Route, BeatVolumeSize, true);
            AddSignal(Prefab, Route, StorySignal::ReachedLocation, {}, static_cast<int>(Next), false);
            JsonValue Transition = JsonObject();
            Transition.Members["Fact"] = JsonString(Fact);
            Transition.Members["NextLevel"] = JsonString(NextLevel);
            AddGame(Prefab, Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));
        }

        void AddArrivalSpawn(PrefabBuilder& Prefab, const std::string& Director, const std::string& Jake, const std::string& SpawnId,
            const std::string& AnchorEntity)
        {
            JsonValue Spawns = JsonArray();
            Spawns.Items.push_back(SpawnPoint(SpawnId, AnchorEntity, Core::SpawnRule::Arrival));
            Spawns.Items.push_back(SpawnPoint(SpawnId, AnchorEntity, Core::SpawnRule::Checkpoint));
            JsonValue SpawnFields = JsonObject();
            SpawnFields.Members["Player"] = JsonString(Jake);
            SpawnFields.Members["Spawns"] = std::move(Spawns);
            AddGame(Prefab, Director, PlayerSpawnComponentTypeId, "PlayerSpawnComponent", std::move(SpawnFields));
        }

        /** Environment, set piece, anchors, PROVISIONAL ground and Jake at the arrival anchor. */
        struct MoranScene
        {
            std::map<std::string, std::string> Anchors;
            std::string Jake;
            std::string Director;
        };

        /**
         * Tidewater: the sea laps at the coast, piers and stilts (MORAN_OPENING_WORLD_AUTHORITY 3.3 and 3.4) but every
         * anchor stays on authored ground. OpenSea: anchors at sea level are on the water.
         */
        enum class MoranWater
        {
            Tidewater,
            OpenSea
        };

        MoranScene BeginMoranScene(Session& Work, PrefabBuilder& Prefab, const std::string& Layout, const std::string& Mesh,
            const std::string& Arrival, const std::string& SpawnId, const MoranWater Water, const std::set<std::string>& OnShip = {},
            const std::set<std::string>& Rafts = {})
        {
            MoranScene Scene;
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);
            const bool Sea = Water == MoranWater::OpenSea;
            const std::vector<Footprint> Ground = AddSetPiece(Work, Prefab, Stem(Mesh), Mesh);
            std::vector<RouteAnchor> Route;
            for (const auto& [Name, At] : LayoutAnchors(Work, Layout))
            {
                const bool OnWater = OnShip.count(Name) || (Sea && At.Z < SeaLevelTolerance && At.Z > -SeaLevelTolerance);
                Route.push_back({Name, At, OnWater, OnWater && Rafts.count(Name) != 0});
                Scene.Anchors[Name] = Prefab.AddEntity("Anchor " + Name, At);
            }
            AddProvisionalGround(Work, Prefab, Route, Ground);
            Scene.Jake = AddJake(Work, Prefab, Work.World(Layout, Arrival));
            Scene.Director = Prefab.AddEntity("Moran Director", {});
            AddArrivalSpawn(Prefab, Scene.Director, Scene.Jake, SpawnId, Scene.Anchors[Arrival]);
            return Scene;
        }

        std::string BuildCamp(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/DriftwoodCamp/DriftwoodCamp_Layout.json";
            PrefabBuilder Prefab("L_DriftwoodCamp");
            const MoranScene Scene = BeginMoranScene(Work, Prefab, Layout, "ContentSource/World/Moran/DriftwoodCamp/SM_DriftwoodCamp_Alpha.gltf",
                "Arrival", "Spawn.Moran.DriftwoodCamp.Arrival", MoranWater::Tidewater);
            // First safe rest after the raid (MORAN_OPENING_WORLD_AUTHORITY 3.1): the second legal autosave.
            AddSignal(Prefab, AddInteraction(Prefab, "Camp Shelter", Work.World(Layout, "Shelter")), StorySignal::Rest, {}, 0, true, false);
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, "ContentSource/World/Moran/DriftwoodCamp/SM_DriftwoodCamp_Alpha.gltf"),
                {{"Shelter", 1.8, 1.6, 15.0, "SM_cargo_crate"}, {"Shelter", 2.6, 0.4, 80.0, "SM_cargo_crate"}, {"Shelter", 2.3, -1.2, 0.0, "SM_oak_barrel"},
                    {"Shelter", -1.6, 2.2, 30.0, "SM_rope_coil"}, {"Fire", 2.2, 1.2, 0.0, "SM_weapon_rack"}, {"Fire", -2.0, -1.4, 50.0, "SM_fishing_net"}});
            AddRouteExit(Work, Prefab, Layout, "Route.MirasCove", Core::OpeningLocation::MirasCove, "World.MirasCoveReached", "L_MirasCove",
                Scene.Director);
            return Prefab.Write();
        }

        std::string BuildMirasCove(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/MirasCove/MirasCove_Layout.json";
            PrefabBuilder Prefab("L_MirasCove");
            const MoranScene Scene = BeginMoranScene(Work, Prefab, Layout, "ContentSource/World/Moran/MirasCove/SM_MirasCove_Alpha.gltf",
                "Arrival", "Spawn.Moran.MirasCove.Arrival", MoranWater::Tidewater);
            // met -> available -> recruited at the three authored anchors; arrival alone never recruits.
            AddSignal(Prefab, AddPerson(Work, Prefab, "Mira", Work.World(Layout, "Mira")), StorySignal::CrewMet, "crew.mira");
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, "ContentSource/World/Moran/MirasCove/SM_MirasCove_Alpha.gltf"),
                {{"BoatWork", 1.8, 1.2, 0.0, "SM_fishing_net"}, {"BoatWork", -1.6, 1.8, 20.0, "SM_rope_coil"}, {"BoatWork", 2.2, -1.4, 60.0, "SM_anchor"},
                    {"BoatWork", -2.2, -1.2, 0.0, "SM_oak_barrel"}, {"Mira", 2.0, 1.8, 30.0, "SM_cargo_crate"}});
            AddSignal(Prefab, AddInteraction(Prefab, "Mira Boat Work", Work.World(Layout, "BoatWork")), StorySignal::CrewRecruitmentAvailable, "crew.mira");
            AddSignal(Prefab, AddInteraction(Prefab, "Mira Recruitment Conversation", Work.World(Layout, "RecruitmentConversation")),
                StorySignal::CrewRecruited, "crew.mira");
            AddRouteExit(Work, Prefab, Layout, "Route.Mangroves", Core::OpeningLocation::MangroveShallows, "World.MangroveShallowsReached",
                "L_MangroveShallows", Scene.Director);
            return Prefab.Write();
        }

        std::string BuildMangroves(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/Mangroves/Mangroves_Layout.json";
            PrefabBuilder Prefab("L_MangroveShallows");
            const MoranScene Scene = BeginMoranScene(Work, Prefab, Layout, "ContentSource/World/Moran/Mangroves/SM_MangrovesRoute_Alpha.gltf",
                "Entry", "Spawn.Moran.MangroveShallows.Entry", MoranWater::Tidewater);
            const Vec3d Tom = Work.World(Layout, "BigTom");
            // Big Tom's field forge at his work event.
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, "ContentSource/World/Moran/Mangroves/SM_MangrovesRoute_Alpha.gltf"),
                {{"WorkEvent", 1.6, 1.0, 20.0, "SM_forge_anvil"}, {"WorkEvent", 2.8, -0.6, 0.0, "L_forge_brazier"}, {"WorkEvent", -1.4, 2.0, 0.0, "SM_weapon_rack"},
                    {"WorkEvent", -2.2, -1.2, 45.0, "SM_cargo_crate"}, {"BigTom", -2.0, 1.6, 0.0, "SM_oak_barrel"}});
            AddSignal(Prefab, AddPerson(Work, Prefab, "Big Tom", Tom), StorySignal::CrewMet, "crew.big_tom");
            AddSignal(Prefab, AddInteraction(Prefab, "Big Tom Work Event", Work.World(Layout, "WorkEvent")), StorySignal::CrewRecruitmentAvailable,
                "crew.big_tom");
            // The layout authors no separate conversation point for Tom: he joins where he stands, after the work.
            AddSignal(Prefab, AddInteraction(Prefab, "Big Tom Joins", Tom), StorySignal::CrewRecruited, "crew.big_tom");
            AddRouteExit(Work, Prefab, Layout, "Route.Koa", Core::OpeningLocation::KoasTradingPost, "World.KoasTradingPostReached",
                "L_KoaTradingPost", Scene.Director);
            return Prefab.Write();
        }

        std::string BuildKoa(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/Koa/KoaTradingPost_Layout.json";
            PrefabBuilder Prefab("L_KoaTradingPost");
            const MoranScene Scene = BeginMoranScene(Work, Prefab, Layout, "ContentSource/World/Moran/Koa/SM_KoaTradingPost_Alpha.gltf",
                "Arrival", "Spawn.Moran.KoasTradingPost.Arrival", MoranWater::Tidewater);
            AddPerson(Work, Prefab, "Koa", Work.World(Layout, "Koa.Counter"));  // services: economy port pending
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, "ContentSource/World/Moran/Koa/SM_KoaTradingPost_Alpha.gltf"),
                {{"ChartTable", 0.0, 0.0, 0.0, "SM_chart_table"}, {"SupplyShelves", 0.0, 0.0, 90.0, "SM_market_stall"},
                    {"SupplyShelves", 2.0, 1.2, 0.0, "SM_cargo_crate"}, {"SupplyShelves", 2.4, -0.2, 30.0, "SM_cargo_crate"},
                    {"SupplyShelves", -2.0, 1.0, 0.0, "SM_oak_barrel"}, {"SupplyShelves", -2.2, -0.4, 0.0, "SM_black_powder_keg"},
                    {"RepairBench", 0.0, 0.0, 0.0, "SM_forge_anvil"}, {"RepairBench", 1.8, 0.8, 0.0, "SM_weapon_rack"},
                    {"RepairBench", -1.6, 1.2, 0.0, "SM_rope_coil"}, {"Koa.Counter", 1.8, 1.6, 0.0, "L_harbor_lantern"}});
            AddRouteExit(Work, Prefab, Layout, "Route.GalleonCove", Core::OpeningLocation::GalleonCove, "World.GalleonCoveReached",
                "L_GalleonCove", Scene.Director);
            return Prefab.Write();
        }

        std::string AddLaLiberacion(Session& Work, PrefabBuilder& Prefab, const std::string& Name, const Vec3d& At)
        {
            const std::string Mesh = "ContentSource/Ships/LaLiberacion/SM_LaLiberacion_Alpha.gltf";
            const std::string Ship = Prefab.AddEntity(Name, At);
            Prefab.AddComponent(Ship, "AZ::Render::EditorMeshComponent", MeshComponent(Work.RenderModel(Mesh)));
            AddMeshCollider(Prefab, Ship, Work.CollisionMesh(Mesh));
            AddGame(Prefab, Ship, ShipVoyageComponentTypeId, "ShipVoyageComponent");
            JsonValue Guns = JsonObject();
            Guns.Members["PlayerAligned"] = JsonBool(true);
            AddGame(Prefab, Ship, NavalCombatComponentTypeId, "NavalCombatComponent", std::move(Guns));
            return Ship;
        }

        std::string BuildGalleonCove(Session& Work)
        {
            const std::string Layout = "ContentSource/World/Moran/GalleonCove/GalleonCove_Layout.json";
            PrefabBuilder Prefab("L_GalleonCove");
            // The Helm stands on the ship (no pad); Esteban and the harbor control post are people on the water (rafts).
            const MoranScene Scene = BeginMoranScene(Work, Prefab, Layout, "ContentSource/World/Moran/GalleonCove/SM_GalleonCove_Alpha.gltf",
                "Approach", "Spawn.Moran.GalleonCove.Approach", MoranWater::OpenSea, {"Helm"}, {"HarborControl", "Esteban"});
            DressAnchors(Work, Prefab, Layout, GroundSampler(Work, "ContentSource/World/Moran/GalleonCove/SM_GalleonCove_Alpha.gltf"),
                {{"Approach", 3.0, 2.5, 0.0, "L_harbor_lantern"}, {"Approach", 3.6, -2.4, 20.0, "SM_cargo_crate"},
                    {"Approach", 4.2, -1.4, 70.0, "SM_oak_barrel"}, {"Approach", 2.4, 3.8, 0.0, "SM_rope_coil"}});
            // Taking the harbor control post clears the cove and frees Esteban to sign on.
            AddSignal(Prefab, AddInteraction(Prefab, "Harbor Control", Work.World(Layout, "HarborControl")), StorySignal::GalleonCoveCleared);
            AddSignal(Prefab, AddInteraction(Prefab, "Harbor Control Crew Records", Work.World(Layout, "HarborControl")),
                StorySignal::CrewRecruitmentAvailable, "crew.esteban");
            const Vec3d Esteban = Work.World(Layout, "Esteban");
            AddSignal(Prefab, AddPerson(Work, Prefab, "Esteban", Esteban), StorySignal::CrewMet, "crew.esteban");
            AddSignal(Prefab, AddInteraction(Prefab, "Esteban Signs On", Esteban), StorySignal::CrewRecruited, "crew.esteban");
            // The cove anchors were authored against the 9.2 m greybox; the brig follows LaLiberacion_Layout
            // (about 30 m). She lies off the berth so her starboard rail meets the boarding pier, where a
            // boarding stair climbs over the rail; the helm interaction stands at her wheel on the fore deck.
            const Art::CoveBerth Berth = Art::Kit::Cove();
            const Vec3d BerthAt = Work.World(Layout, "ImpoundBerth");
            const Vec3d Boarding = Work.World(Layout, "LaLiberacionBoarding");
            const Vec3d ShipAt{BerthAt.X + Berth.OffsetX, BerthAt.Y + Berth.OffsetY, BerthAt.Z};
            AddLaLiberacion(Work, Prefab, "La Liberacion", ShipAt);
            {
                std::string StairCollision;
                const double Rail = BerthAt.Y + Berth.OffsetY - Berth.RailHalfWidth;
                const std::string StairMesh = Work.Kit.BoardingStair(Rail - Berth.StairFrom - Boarding.Y, Berth.RailTop - Boarding.Z,
                    Berth.RailTop - Berth.DeckZ, StairCollision);
                const std::string Stair = Prefab.AddEntity("La Liberacion Boarding Stair", {Boarding.X, Boarding.Y + Berth.StairFrom, Boarding.Z});
                Prefab.AddComponent(Stair, "AZ::Render::EditorMeshComponent", MeshComponent(Work.Model(StairMesh)));
                AddMeshCollider(Prefab, Stair, Work.ArtCollision("Assets/Art/Collision/" + Stem(StairMesh) + "_Collision.gltf", StairCollision));
            }
            const std::string Gangway = Prefab.AddEntity("La Liberacion Gangway", Boarding);
            AddBoxCollider(Prefab, Gangway, BeatVolumeSize, true);
            AddSignal(Prefab, Gangway, StorySignal::LaLiberacionBoarded, {}, 0, false);
            AddSignal(Prefab, AddInteraction(Prefab, "La Liberacion Helm", {ShipAt.X + Berth.HelmX, ShipAt.Y, ShipAt.Z + Berth.HelmZ}),
                StorySignal::LaLiberacionHelmSecured);
            // A Ship to Take ends only once La Liberacion clears the harbor under her own movement.
            const std::string Exit = Prefab.AddEntity("Harbor Exit", Work.World(Layout, "HarborExit"));
            AddBoxCollider(Prefab, Exit, HarborExitVolume, true);
            AddSignal(Prefab, Exit, StorySignal::LaLiberacionHarborCleared, {}, 0, false);
            JsonValue Transition = JsonObject();
            Transition.Members["MissionId"] = JsonString("Main.C02.02.AShipToTake");
            Transition.Members["NextLevel"] = JsonString(std::string(Core::MissionCatalog::LevelFor("Main.C02.03.FirstWake")));
            AddGame(Prefab, Scene.Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));

            Work.Cover("Main.C02.01.ShatteredCoast", "L_DriftwoodBeach", "StoryTrigger RecoveryComplete (activates after Undertow)",
                "StoryTrigger GalleonCoveCleared on Harbor Control in L_GalleonCove, walked via L_DriftwoodCamp, L_MirasCove "
                "(Mira met/available/recruited), L_MangroveShallows (Big Tom), L_KoaTradingPost",
                "Spawn.Moran.DriftwoodBeach.Recovery", "Main.C02.02.AShipToTake in L_GalleonCove");
            Work.Cover("Main.C02.02.AShipToTake", "L_GalleonCove", "StoryTrigger GalleonCoveCleared (activates)",
                "Gangway LaLiberacionBoarded, Helm LaLiberacionHelmSecured (core crew recruited), La Liberacion through Harbor Exit "
                "(LaLiberacionHarborCleared)",
                "Spawn.Moran.GalleonCove.Approach", "MapTransition -> L_OpenSea_FirstWake");
            return Prefab.Write();
        }

        std::string BuildFirstWake(Session& Work)
        {
            const std::string Route = "ContentSource/World/OpenSea/FirstWake_Route.json";
            const JsonValue* Root = Work.Json(Route);
            const JsonValue* FastTravel = Root ? Root->Find("fastTravel") : nullptr;
            if (!FastTravel || FastTravel->Type != JsonValue::Kind::Bool || FastTravel->Boolean)
            {
                Work.Error(Route + ": First Wake must declare fastTravel false");
            }
            PrefabBuilder Prefab("L_OpenSea_FirstWake");
            AddEnvironment(Work, Prefab);
            AddSea(Work, Prefab);
            std::map<std::string, std::string> Anchors;
            for (const auto& [Name, At] : LayoutAnchors(Work, Route)) Anchors[Name] = Prefab.AddEntity("Anchor " + Name, At);
            const Vec3d Start = Work.World(Route, "GalleonCove.HarborExit");
            AddLaLiberacion(Work, Prefab, "La Liberacion", Start);
            const std::string Jake = AddJake(Work, Prefab, {Start.X, Start.Y, Start.Z + WeatherDeckHeight});
            const std::string Director = Prefab.AddEntity("First Wake Director", {});
            const std::string Deck = Prefab.AddEntity("Anchor La Liberacion Deck", {Start.X, Start.Y, Start.Z + WeatherDeckHeight});
            AddArrivalSpawn(Prefab, Director, Jake, "Spawn.FirstWake.Helm", Deck);
            // Jake takes the helm outside the cove; Rexa is reached only by sailing the authored distance.
            const std::string Departure = Prefab.AddEntity("First Wake Departure", Start);
            AddBoxCollider(Prefab, Departure, HarborExitVolume, true);
            AddSignal(Prefab, Departure, StorySignal::BeginFirstWake, {}, 0, false);
            const std::string Arrival = Prefab.AddEntity("Rexa Approach", Work.World(Route, "RexaHarbor.Approach"));
            AddBoxCollider(Prefab, Arrival, ShipArrivalVolume, true);
            AddSignal(Prefab, Arrival, StorySignal::ReachRexaHarbor, {}, 0, false);
            JsonValue Transition = JsonObject();
            Transition.Members["MissionId"] = JsonString("Main.C02.03.FirstWake");
            Transition.Members["NextLevel"] = JsonString(std::string(Core::MissionCatalog::LevelFor("Main.C03.01.RexaHarbor")));
            AddGame(Prefab, Director, MapTransitionComponentTypeId, "MapTransitionComponent", std::move(Transition));
            Work.Cover("Main.C02.03.FirstWake", "L_OpenSea_FirstWake", "StoryTrigger BeginFirstWake at the Galleon Cove harbor exit",
                "La Liberacion sails 4.5 km to Rexa Approach (ReachRexaHarbor); no water fast travel", "Spawn.FirstWake.Helm",
                "MapTransition -> L_RexaHarbor (Main.C03.01.RexaHarbor)");
            return Prefab.Write();
        }

        /** Every ContentSource/Story contract, validated against the campaign (fails closed). */
        bool LoadStoryContracts(Session& Work, const fs::path& Repo, std::vector<Core::StoryMissionContract>& Out)
        {
            std::vector<std::string> Paths;
            std::error_code Failure;
            for (auto It = fs::recursive_directory_iterator(Repo / "ContentSource/Story", Failure);
                 !Failure && It != fs::recursive_directory_iterator(); It.increment(Failure))
            {
                const std::string File = It->path().filename().string();
                if (It->is_regular_file() && File.size() > 5 && File[0] == 'C' && std::isdigit(static_cast<unsigned char>(File[1])) &&
                    It->path().extension() == ".json")
                {
                    Paths.push_back(fs::relative(It->path(), Repo).generic_string());
                }
            }
            std::sort(Paths.begin(), Paths.end());
            if (Paths.empty())
            {
                Work.Error("no ContentSource/Story mission contracts");
                return false;
            }
            std::vector<std::string> Errors;
            for (const std::string& Path : Paths)
            {
                const JsonValue* Root = Work.Json(Path);
                if (!Root) continue;
                Core::StoryMissionContract Contract;
                if (!ParseStoryContract(*Root, Path, Contract, Errors)) continue;
                const std::string Naval = "ContentSource/Naval/" + fs::path(Path).stem().string() + ".naval.json";
                if (fs::exists(Repo / Naval))
                {
                    if (const JsonValue* NavalRoot = Work.Json(Naval)) MergeNavalContract(*NavalRoot, Naval, Contract, Errors);
                }
                Core::ValidateStoryContract(Contract, Errors);
                Out.push_back(std::move(Contract));
            }
            for (std::string& Error : Errors) Work.Error(std::move(Error));
            return Work.Ok();
        }
    }

    bool MaterializeCampaign(const fs::path& RepoRoot, MaterializeResult& Out)
    {
        Out = {};
        Session Work(RepoRoot, Out);
        try
        {
            const std::pair<const char*, std::string (*)(Session&)> Levels[] = {
                {"L_HarlowOpening", &BuildHarlow}, {"L_DriftwoodBeach", &BuildDriftwood}, {"L_DriftwoodCamp", &BuildCamp},
                {"L_MirasCove", &BuildMirasCove}, {"L_MangroveShallows", &BuildMangroves}, {"L_KoaTradingPost", &BuildKoa},
                {"L_GalleonCove", &BuildGalleonCove}, {"L_OpenSea_FirstWake", &BuildFirstWake}};
            for (const auto& [Name, Build] : Levels)
            {
                std::string Prefab = Build(Work);
                Work.Emit(ProjectDir + "/Levels/" + Name + "/" + Name + ".prefab", std::move(Prefab));
            }

            std::vector<Core::StoryMissionContract> Story;
            if (LoadStoryContracts(Work, RepoRoot, Story))
            {
                for (const Core::StoryMissionContract& Contract : Story)
                {
                    std::string Prefab = BuildStoryMission(Work, Contract);
                    Work.Emit(ProjectDir + "/Levels/" + Contract.MapId + "/" + Contract.MapId + ".prefab", std::move(Prefab));
                }
            }
            std::string Credits = BuildCredits(Work);
            Work.Emit(ProjectDir + "/Levels/L_Credits/L_Credits.prefab", std::move(Credits));
            Work.Emit(ProjectDir + "/Levels/L_FrontEnd/L_FrontEnd.prefab", BuildFrontEnd(Work));
            Work.Emit(ProjectDir + "/Levels/L_World/L_World.prefab", BuildWorld(Work));
            Work.EmitArt();

            // Physical coverage: every catalogue mission with a materialised level contract.
            JsonValue Missions = JsonObject();
            int Covered = 0;
            for (const Core::MissionDefinition& Mission : Core::MissionCatalog::Missions())
            {
                const auto Row = Work.CoverageRows().find(std::string(Mission.Id));
                if (Row == Work.CoverageRows().end())
                {
                    JsonValue Missing = JsonObject();
                    Missing.Members["level"] = JsonString(Core::MissionCatalog::LevelFor(Mission.Id));
                    Missing.Members["status"] = JsonString("NOT MATERIALISED");
                    Missions.Members[std::string(Mission.Id)] = std::move(Missing);
                    continue;
                }
                JsonValue Entry = Row->second;
                if (Entry.Find("level")->Text != Core::MissionCatalog::LevelFor(Mission.Id))
                {
                    Work.Error(std::string(Mission.Id) + " is materialised in " + Entry.Find("level")->Text + ", not its campaign level");
                }
                if (Entry.Find("completion")->Text.empty())
                {
                    Work.Error(std::string(Mission.Id) + " has no materialised completion");
                }
                Entry.Members["status"] = JsonString("MATERIALISED");
                Missions.Members[std::string(Mission.Id)] = std::move(Entry);
                ++Covered;
            }
            if (Covered != Core::MissionCatalog::MissionCount)
            {
                Work.Error("physical coverage " + std::to_string(Covered) + "/" + std::to_string(Core::MissionCatalog::MissionCount) +
                    ": every campaign mission needs a materialised level contract");
            }
            JsonValue Coverage = JsonObject();
            Coverage.Members["covered"] = JsonNumber(Covered);
            Coverage.Members["total"] = JsonNumber(Core::MissionCatalog::MissionCount);
            Coverage.Members["missions"] = std::move(Missions);
            Work.Emit(ProjectDir + "/Levels/PhysicalCoverage.json", JsonWriter::Write(Coverage, 2));
        }
        catch (const std::exception& Failure)
        {
            Work.Error(Failure.what());
        }
        if (!Work.Ok())
        {
            Out.Files.clear();
            return false;
        }
        Out.Files.push_back({ProjectDir + "/Levels/Materialized.json", Work.Manifest()});
        return true;
    }

    bool ApplyMaterialization(const fs::path& RepoRoot, const MaterializeResult& Result, const bool Check, std::vector<std::string>& OutStale)
    {
        OutStale.clear();
        bool Ok = true;
        for (const MaterializedFile& File : Result.Files)
        {
            const fs::path Target = RepoRoot / File.RelativePath;
            bool Exists = false;
            std::string Current;
            {
                // Closed before any write: Windows does not replace files that are still open.
                std::ifstream Existing(Target, std::ios::binary);
                Exists = static_cast<bool>(Existing);
                if (Exists) Current.assign((std::istreambuf_iterator<char>(Existing)), std::istreambuf_iterator<char>());
            }
            const bool Same = Exists && Current == File.Content;
            if (Same)
            {
                continue;
            }
            OutStale.push_back(File.RelativePath);
            if (Check)
            {
                Ok = false;
                continue;
            }
            std::error_code Failure;
            fs::create_directories(Target.parent_path(), Failure);
            std::ofstream Stream(Target, std::ios::binary | std::ios::trunc);
            Stream << File.Content;
            if (!Stream)
            {
                Ok = false;
            }
        }
        return Ok;
    }
}
