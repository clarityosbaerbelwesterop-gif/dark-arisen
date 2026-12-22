// Creature bosses of docs/design/bosses, built from their documents' visual descriptions. They are being superseded,
// boss by boss, by the Blender forge (.claude/skills/blender, section 6). Static meshes in the bind
// pose; their rigs and motions are later work. Only + - * / and sqrt (and the kit's series sine and cosine) reach the
// output, so every compiler writes the same bytes.

#include "ArtKit.h"
#include "ArtKitCore.h"
#include "ArtKitLibrary.h"

#include <algorithm>
#include <cmath>

namespace DarkArisen::Tools::Art
{
    namespace
    {
        Material Flesh(const char* Name, const double R, const double G, const double B, const double Roughness)
        {
            Material M;
            M.Name = Name;
            M.BaseColor = {R, G, B, 1.0};
            M.Roughness = Roughness;
            return M;
        }

        /** A scanned CC0 surface (Poly Haven, Scanned.lock) tinted to the creature's colour, at Tile metres a repeat. */
        Material Hide(const char* Name, const char* Set, const double R, const double G, const double B, const double Tile, const double RoughScale)
        {
            Material M;
            const std::string Base = std::string("Scanned/") + Set + "/" + Set;
            M.Name = Name;
            M.BaseColorTexture = Base + "_diff_2k.jpg";
            M.NormalTexture = Base + "_nor_gl_2k.jpg";
            M.OrmTexture = Base + "_arm_2k.jpg";
            M.BaseColor = {R, G, B, 1.0};
            M.Roughness = RoughScale;
            M.MetresPerTile = Tile;
            return M;
        }

        /** Dome of radius R springing at Z (Rise tall) over (X, Y). */
        void Dome(Mesh& Out, const Material& M, const double X, const double Y, const double Z, const double R, const double Rise, const int Sides)
        {
            std::vector<Ring> Rings;
            for (int K = 0; K <= 6; ++K)
            {
                const double A = Pi / 2 * K / 6.0, Radius = std::max(R * Cos(A), 0.004);
                Rings.push_back(Ellipse(X, Y, Z + Rise * Sin(A), Radius, Radius, Sides));
            }
            Out.Loft(M, Rings, true);
        }

        /** One cross-section of a body along X: half width, half height, the centre's height, and how flat the underside is. */
        struct Section
        {
            double X, HalfWidth, HalfHeight, Z, Belly;
        };

        /**
         * A body lofted through sections along X, the back (Upper) and the underside (Lower) in their own materials. Each
         * ring runs from one flank over the back (or under the belly) to the other.
         */
        void LoftBody(Mesh& Out, const Material& Flank, const Material& Spine, const Material& Lower, const std::vector<Section>& Sections, const int Steps)
        {
            // the back in three bands (right flank, the dark spine, left flank), the underside in one
            struct Band { int From, To; bool Top; const Material* M; };
            const int S0 = Steps * 3 / 8, S1 = Steps - Steps * 3 / 8;
            const Band Bands[] = {{0, S0, true, &Flank}, {S0, S1, true, &Spine}, {S1, Steps, true, &Flank}, {0, Steps, false, &Lower}};
            for (const Band& B : Bands)
            {
                std::vector<std::vector<V3>> Rings;
                for (const Section& S : Sections)
                {
                    std::vector<V3> Ring;
                    for (int K = B.From; K <= B.To; ++K)
                    {
                        const double A = Pi * K / Steps;  // 0 at the right flank (-Y) to pi at the left (+Y)
                        const double Y = -S.HalfWidth * Cos(A), Up = S.HalfHeight * Sin(A);
                        Ring.push_back({S.X, B.Top ? Y : -Y, B.Top ? S.Z + Up : S.Z - Up * S.Belly});
                    }
                    Rings.push_back(Ring);
                }
                Out.Loft(*B.M, Rings, false, !B.Top);
            }
        }

        /** Where the body's back lies at X (for laying scutes and growths on it). */
        double BackAt(const std::vector<Section>& Sections, const double X, double& HalfWidth)
        {
            for (std::size_t K = 0; K + 1 < Sections.size(); ++K)
                if (X >= Sections[K].X && X <= Sections[K + 1].X)
                {
                    const double T = (X - Sections[K].X) / (Sections[K + 1].X - Sections[K].X);
                    HalfWidth = Sections[K].HalfWidth + (Sections[K + 1].HalfWidth - Sections[K].HalfWidth) * T;
                    return Sections[K].Z + Sections[K].HalfHeight + (Sections[K + 1].Z + Sections[K + 1].HalfHeight - Sections[K].Z - Sections[K].HalfHeight) * T;
                }
            HalfWidth = 0.0;
            return 0.0;
        }

        /** Point at T (0..1) along a polyline, by equal shares per segment. */
        V3 Along(const std::vector<V3>& Path, const double T)
        {
            const double Segments = static_cast<double>(Path.size() - 1), At = Clamp(T, 0.0, 1.0) * Segments;
            const std::size_t K = std::min(static_cast<std::size_t>(At), Path.size() - 2);
            const double F = At - static_cast<double>(K);
            return Path[K] + (Path[K + 1] - Path[K]) * F;
        }

        /** An ellipsoid cap (half-ellipsoid) facing +X at C: Tall, Wide, Deep half sizes. */
        void FrontCap(Mesh& Out, const Material& M, const V3& C, const double Tall, const double Wide, const double Deep, const int Sides)
        {
            Out.Push(Xf::Translate(C) * Xf::RotateY(Pi / 2) * Xf::Scale({Tall, Wide, Deep}));
            Dome(Out, M, 0, 0, 0, 1.0, 1.0, Sides);
            Out.Pop();
        }

        /** A sharpened feather: a long blade from Root along Dir, widest a third of the way, lying across Normal. */
        void Feather(Mesh& Out, const Material& M, const V3& Root, const V3& Dir, const V3& Normal, const double Length, const double Width)
        {
            const V3 Side = Normalize(Cross(Normal, Dir)) * (Width * 0.5), Lift = Normal * (0.02 * Length);
            Out.Quad(M, Root, Root + Dir * (Length * 0.32) + Side + Lift, Root + Dir * Length + Lift * 2.0, Root + Dir * (Length * 0.32) - Side + Lift, true);
        }

        /** A closed ellipsoid at C with half sizes Rx, Ry, Rz. */
        void Ellipsoid(Mesh& Out, const Material& M, const V3& C, const double Rx, const double Ry, const double Rz, const int Sides)
        {
            Out.Push(Xf::Translate(C) * Xf::Scale({Rx, Ry, Rz}));
            Dome(Out, M, 0, 0, 0, 1.0, 1.0, Sides);
            Out.Push(Xf::Scale({1.0, 1.0, -1.0}));
            Dome(Out, M, 0, 0, 0, 1.0, 1.0, Sides);
            Out.Pop();
            Out.Pop();
        }
    }

    /**
     * Sturmkralle, the Sky Terror (sturmkralle_sky_terror.md 2): a massive raptor, part eagle, part condor, part something
     * older; eight metres tall standing, twenty metres across the wings; blue-black feathers streaked with silver, every
     * one sharpened; talons the length of a man's forearm, curved and golden; amber eyes. The storm clouds at her wing tips
     * and the lightning between her primaries are effects of the fight, not of the model. Facing +X, wings spread, standing
     * on z = 0.
     */
    Mesh BuildSturmkralle()
    {
        Mesh Out("SM_Art_Creature_Sturmkralle");
        const Material Down = Flesh("M_Art_Sturm_Down", 0.05, 0.06, 0.09, 0.7);
        const Material Black = Flesh("M_Art_Sturm_Feather", 0.07, 0.08, 0.12, 0.38);
        const Material Silver = Flesh("M_Art_Sturm_FeatherSilver", 0.5, 0.54, 0.6, 0.3);
        const Material Streak = Flesh("M_Art_Sturm_FeatherStreak", 0.2, 0.23, 0.3, 0.34);
        const Material Scale = Hide("M_Art_Sturm_Scale", "rock_pitted_mossy", 0.45, 0.42, 0.3, 0.25, 0.8);
        const Material Horn = Flesh("M_Art_Sturm_Beak", 0.16, 0.16, 0.18, 0.32);
        Material Gold = Flesh("M_Art_Sturm_Talon", 0.86, 0.66, 0.28, 0.28);
        Gold.Metallic = 0.85;
        Material Eye = Flesh("M_Art_Sturm_Eye", 1.0, 0.62, 0.12, 0.15);
        Eye.Emissive = {1.0, 0.58, 0.1};
        Eye.EmissiveStrength = 2.5;
        Rng R(0x5778u);
        const auto Plume = [&]() -> const Material& { const double U = R.Unit(); return U < 0.14 ? Silver : U < 0.36 ? Streak : Black; };

        // the body, tilted upright from the hips; laid over with sharpened feathers pointing to the tail
        const V3 Hip{-0.3, 0.0, 3.6};
        const double Tilt = -0.75;
        const std::vector<Section> Body{{-2.7, 0.35, 0.3, 0, 1}, {-2.0, 0.9, 0.8, 0, 1}, {-1.0, 1.25, 1.1, 0, 1}, {0.0, 1.35, 1.2, 0, 1},
                                        {1.0, 1.3, 1.15, 0.05, 1}, {2.0, 1.0, 0.95, 0.1, 1}, {2.7, 0.72, 0.72, 0.1, 1}};
        Out.Push(Xf::Translate(Hip) * Xf::RotateY(Tilt));
        LoftBody(Out, Down, Down, Down, Body, 16);
        int Row = 0;
        for (double X = -2.5; X <= 2.55; X += 0.3, ++Row)
        {
            double Half = 0.0;
            BackAt(Body, X, Half);
            std::size_t K = 0;
            while (K + 2 < Body.size() && X > Body[K + 1].X) ++K;
            const double T = Clamp((X - Body[K].X) / (Body[K + 1].X - Body[K].X), 0.0, 1.0);
            const double Hh = Lerp(Body[K].HalfHeight, Body[K + 1].HalfHeight, T), Zc = Lerp(Body[K].Z, Body[K + 1].Z, T);
            const int Count = std::max(8, static_cast<int>(Pi * (Half + Hh) / 0.3));
            for (int F = 0; F < Count; ++F)
            {
                const double A = 2.0 * Pi * (F + 0.5 * (Row % 2)) / Count;
                const V3 N = Normalize({0.0, -Cos(A) / Half, Sin(A) / Hh});
                const V3 P{X, -Half * Cos(A), Zc + Hh * Sin(A)};
                Feather(Out, Plume(), P + N * 0.02, Normalize(V3{-1.0, 0, 0} + N * 0.12), N, 0.95, 0.4);
            }
        }
        // the tail: a fan of long blades
        for (int F = 0; F < 11; ++F)
        {
            const double Spread = -0.5 + F / 10.0;
            Feather(Out, F % 4 == 1 ? Silver : Black, {-2.6, Spread * 0.5, 0.05 * (F % 2)}, Normalize({-1.0, Spread * 0.7, -0.15}), {0, 0, 1}, 3.0 - 0.6 * std::abs(Spread), 0.55);
        }
        Out.Pop();

        // neck and its ruff, the condor in her
        const V3 Neck0{1.45, 0.0, 5.2}, Neck1{1.78, 0.0, 6.9};
        Out.Tube(Down, Neck0, Neck1, 0.78, 0.5, 14);
        for (int Ring = 0; Ring < 3; ++Ring)
            for (int F = 0; F < 22; ++F)
            {
                const double A = 2.0 * Pi * (F + 0.5 * Ring) / 22, Z = 5.6 + 0.32 * Ring;
                const V3 Out1{Cos(A), Sin(A), 0.0};
                Feather(Out, Ring == 2 ? Silver : (F % 3 ? Streak : Silver), V3{1.5 + 0.06 * Ring, 0.0, Z} + Out1 * (0.72 - 0.08 * Ring), Normalize(Out1 + V3{0, 0, -0.9}), Out1, 1.1 - 0.15 * Ring, 0.36);
            }

        for (int Ring = 0; Ring < 3; ++Ring)
            for (int F = 0; F < 18; ++F)
            {
                const double A = 2.0 * Pi * (F + 0.5 * Ring) / 18, T = 0.45 + 0.2 * Ring;
                const V3 Axis = Neck0 + (Neck1 - Neck0) * T, N{Cos(A), Sin(A), 0.0};
                Feather(Out, Plume(), Axis + N * Lerp(0.78, 0.5, T), Normalize(N * 0.35 + V3{0, 0, -1}), N, 0.7, 0.32);
            }
        // the head: an eagle's skull, a hooked beak, a hard brow over amber eyes, a crest of blades swept back
        const V3 Head{1.9, 0.0, 7.35};
        Ellipsoid(Out, Down, Head, 0.72, 0.5, 0.55, 16);
        Out.Tube(Horn, {2.45, 0.0, 7.36}, {2.95, 0.0, 7.3}, 0.24, 0.17, 12);
        Out.Tube(Horn, {2.95, 0.0, 7.3}, {3.2, 0.0, 7.12}, 0.17, 0.1, 12);
        Out.Tube(Horn, {3.2, 0.0, 7.12}, {3.2, 0.0, 6.86}, 0.1, 0.015, 10);
        Out.Tube(Horn, {2.45, 0.0, 7.18}, {2.92, 0.0, 7.1}, 0.16, 0.07, 10);
        for (const double S : {-1.0, 1.0})
        {
            Ellipsoid(Out, Eye, {2.26, S * 0.37, 7.47}, 0.07, 0.05, 0.08, 10);
            Out.Tube(Black, {2.02, S * 0.45, 7.62}, {2.44, S * 0.3, 7.6}, 0.09, 0.05, 8);
        }
        for (int F = 0; F < 12; ++F)
        {
            const double Y = -0.36 + 0.065 * F, Up = 1.0 - std::abs(Y) * 1.6;
            Feather(Out, Plume(), {2.0, Y, 7.68 + 0.12 * Up}, Normalize({-1.0, Y * 0.6, 0.25 * Up}), {0, 0, 1}, 0.9 + 0.3 * Up, 0.22);
        }
        for (const double Dx : {0.35, 0.1, -0.2, -0.45})
            for (int F = 0; F < 18; ++F)
            {
                const double A = 2.0 * Pi * (F + (Dx > 0.0 ? 0.0 : 0.5)) / 18, Shrink = std::sqrt(std::max(1.0 - (Dx / 0.72) * (Dx / 0.72), 0.1));
                const V3 N{0.0, Cos(A), Sin(A)};
                if (Dx > 0.2 && N.Z < -0.3) continue;  // the throat under the beak stays clear
                Feather(Out, Plume(), Head + V3{Dx, N.Y * 0.5 * Shrink, N.Z * 0.55 * Shrink}, Normalize({-1.0, N.Y * 0.25, N.Z * 0.25}), N, 0.5, 0.22);
            }

        // the wings, spread: a feathered leading edge; primaries off the hand, secondaries off the forearm, coverts over them
        for (const double S : {-1.0, 1.0})
        {
            const V3 Sh{0.75, S * 1.05, 5.25}, El{0.1, S * 3.45, 6.15}, Wr{0.5, S * 5.9, 6.55}, Tp{0.25, S * 7.4, 6.85};  // span 20 m with the primaries
            Out.Tube(Down, Sh, El, 0.28, 0.17, 10);
            Out.Tube(Down, El, Wr, 0.17, 0.11, 10);
            Out.Tube(Down, Wr, Tp, 0.11, 0.05, 8);
            const V3 Up{0, 0, 1};
            for (int F = 0; F < 11; ++F)
            {
                const double T = F / 10.0;
                const V3 Root = Wr + (Tp - Wr) * (0.08 + 0.86 * T);
                Feather(Out, F % 5 == 2 ? Silver : Plume(), Root + V3{0, 0, -0.02 * F}, Normalize({-Lerp(1.0, 0.3, T), S * Lerp(0.25, 1.0, T), -0.03}), Up, Lerp(2.5, 2.9, T), 0.74);
            }
            const std::vector<V3> Arm{Sh, El, Wr};
            for (int F = 0; F < 16; ++F)
            {
                const double T = F / 15.0;
                const V3 Root = Along(Arm, T);
                Feather(Out, Plume(), Root + V3{0, 0, -0.03}, Normalize({-1.0, S * 0.12 * T, -0.04}), Up, Lerp(2.3, 2.8, T), 0.8);
                Feather(Out, Plume(), Root + V3{0.12, 0, 0.06}, Normalize({-1.0, S * 0.1, -0.02}), Up, 1.35, 0.58);
                Feather(Out, Plume(), Root + V3{0.25, 0, 0.12}, Normalize({-1.0, S * 0.08, 0.0}), Up, 0.75, 0.46);
            }
            // the leading edge feathered over: marginal coverts laid along the top of the arm
            for (int F = 0; F < 30; ++F)
            {
                const double T = F / 29.0;
                const V3 Root = Along({Sh, El, Wr, Tp}, T);
                const double Radius = T < 1.0 / 3 ? Lerp(0.28, 0.17, T * 3) : T < 2.0 / 3 ? Lerp(0.17, 0.11, T * 3 - 1) : Lerp(0.11, 0.05, T * 3 - 2);
                Feather(Out, Plume(), Root + V3{Radius * 1.1, 0, Radius * 0.6}, Normalize({-1.0, S * 0.15, -0.12}), Normalize({0.5, 0, 1}), 0.75 + Radius, 0.46);
            }
            for (int F = 0; F < 6; ++F)
            {
                const V3 Root = Wr + (Tp - Wr) * (F / 6.0);
                Feather(Out, Plume(), Root + V3{0.12, 0, 0.06}, Normalize({-0.9, S * 0.45, -0.02}), Up, 1.2, 0.36);
            }
        }

        // legs: feathered thighs, scaled shanks, four toes each with a golden talon a forearm long
        for (const double S : {-1.0, 1.0})
        {
            const V3 Thigh0{-0.35, S * 0.78, 3.35}, Knee{0.0, S * 0.82, 2.0}, Foot{0.22, S * 0.82, 0.42};
            Out.Tube(Down, Thigh0, Knee, 0.62, 0.32, 12);
            for (int F = 0; F < 16; ++F)
            {
                const double A = 2.0 * Pi * F / 16, Z = 3.0 - 0.35 * (F % 3);
                const V3 N{Cos(A), Sin(A), 0.0};
                Feather(Out, Plume(), V3{-0.25, S * 0.8, Z} + N * 0.55, Normalize(V3{0, 0, -1} + N * 0.25), N, 1.0, 0.34);
            }
            Out.Tube(Scale, Knee, Foot, 0.22, 0.17, 10);
            const V3 Toes[] = {{0.95, S * 0.42, -0.24}, {1.0, 0.0, -0.24}, {0.9, -S * 0.36, -0.24}, {-0.75, 0.0, -0.24}};
            for (const V3& Toe : Toes)
            {
                const V3 Tip = Foot + Toe, Dir = Normalize({Toe.X, Toe.Y, 0.0});
                Out.Tube(Scale, Foot, Tip, 0.15, 0.1, 8);
                const V3 C1 = Tip + Dir * 0.2 + V3{0, 0, 0.06}, C2 = C1 + Dir * 0.16 + V3{0, 0, -0.16}, C3 = C2 + Dir * 0.03 + V3{0, 0, -0.17};
                Out.Tube(Gold, Tip, C1, 0.085, 0.07, 8);
                Out.Tube(Gold, C1, C2, 0.07, 0.04, 8);
                Out.Tube(Gold, C2, C3, 0.04, 0.006, 8);
            }
        }
        return Out;
    }

    /**
     * Havfrue Modor (havfrue_modor.md 2.1): about two hundred metres from head to tail tip; serpentine but soft, whale and
     * sea serpent and something without earthly parallel, no hard edges; iridescent skin between deep ocean blue,
     * silver-white and a pale phosphorescent green-gold; eight eyes, each two metres across, in two rows of four, one
     * along either side of the head; a face roughly humanoid in proportion whose features do not quite resolve, the mouth
     * present and closed (her teeth are never shown); the long pale scars of the 1847 harpoons on her left flank and tail.
     * She rises with her head and upper body above the water (3.3) and lights the scene with her own bioluminescence; the
     * rest of her descends in a slow spiral into the dark. Facing +X; z = 0 is the sea's surface.
     */
    Mesh BuildHavfrueModor()
    {
        Mesh Out("SM_Art_Creature_HavfrueModor");
        Material Frill = Flesh("M_Art_Havfrue_Frill", 0.5, 0.66, 0.78, 0.25);
        Frill.DoubleSided = true;
        Frill.Emissive = {0.12, 0.3, 0.32};
        Material Glow = Flesh("M_Art_Havfrue_Light", 0.4, 0.95, 0.88, 0.3);
        Glow.Emissive = {0.36, 1.0, 0.9};
        Glow.EmissiveStrength = 6.0;
        Material Eye = Flesh("M_Art_Havfrue_Eye", 0.02, 0.04, 0.08, 0.03);
        Eye.Emissive = {0.12, 0.28, 0.32};
        Material Scar = Flesh("M_Art_Havfrue_Scar", 0.86, 0.79, 0.78, 0.6);
        Rng R(0x4AF7u);

        struct Knot { V3 P; double W, H; };
        const std::vector<Knot> Spine{{{-6, -14, -138}, 1.2, 0.8}, {{4, -12, -130}, 2.2, 1.8}, {{13, -2, -118}, 3.2, 2.8}, {{16, 12, -104}, 4.2, 3.8},
            {{8, 24, -89}, 5.2, 4.8}, {{-8, 26, -75}, 6.2, 5.8}, {{-20, 16, -60.5}, 7.0, 6.6}, {{-24, 2, -46}, 7.6, 7.2}, {{-22, -6, -31.7}, 8.0, 7.6},
            {{-18, -4, -18.7}, 8.2, 7.8}, {{-15, 0, -8}, 7.8, 7.4}, {{-12, 0, 2}, 7.0, 6.6}, {{-7, 0, 9}, 6.4, 6.0}, {{-1, 0, 13}, 7.2, 6.6},
            {{5, 0, 14.5}, 7.6, 6.8}, {{10, 0, 14}, 6.4, 6.0}, {{13, 0, 13.4}, 4.0, 4.2}, {{14, 0, 13.2}, 0.8, 1.0}};
        const double Last = static_cast<double>(Spine.size() - 1);
        const auto Surface = [&](const double S, const double A, const double Lift, V3* Normal)
        {
            const double At = Clamp(S, 0.0, 1.0) * Last;
            const std::size_t K = std::min(static_cast<std::size_t>(At), Spine.size() - 2);
            const double F = At - static_cast<double>(K);
            const V3 P = Spine[K].P + (Spine[K + 1].P - Spine[K].P) * F, T = Normalize(Spine[K + 1].P - Spine[K].P);
            const V3 Side = Normalize(Cross(T, std::abs(T.Z) > 0.95 ? V3{1, 0, 0} : V3{0, 0, 1})), Up = Cross(Side, T);
            const double W = Lerp(Spine[K].W, Spine[K + 1].W, F) + Lift, H = Lerp(Spine[K].H, Spine[K + 1].H, F) + Lift;
            if (Normal) *Normal = Normalize(Side * (Cos(A) / W) + Up * (Sin(A) / H));
            return P + Side * (W * Cos(A)) + Up * (H * Sin(A));
        };
        // the skin graded round her in twelve bands: deep ocean blue along the back, moonlight silver down the flanks,
        // the pale phosphorescent green-gold beneath; one sheen over all
        std::vector<Material> Skin;
        for (int B = 0; B < 12; ++B)
        {
            const double A = -Pi / 2 + 2.0 * Pi * (B + 0.5) / 12, Up = Sin(A), Flank = 1.0 - std::abs(Up);
            const double Top = Clamp(Up, 0.0, 1.0), Under = Clamp(-Up, 0.0, 1.0);
            Material M = Hide(("M_Art_Havfrue_Skin" + std::to_string(B)).c_str(), "painted_plaster_wall", 0.0, 0.0, 0.0, 6.0, 0.3);
            M.BaseColor = {0.16 * Top + 0.7 * Flank + 0.6 * Under, 0.28 * Top + 0.76 * Flank + 0.7 * Under, 0.46 * Top + 0.82 * Flank + 0.5 * Under, 1.0};
            M.Metallic = 0.35;
            Skin.push_back(M);
        }
        for (int B = 0; B < 12; ++B)
        {
            const double From = -Pi / 2 + 2.0 * Pi * B / 12, To = From + 2.0 * Pi / 12;
            std::vector<std::vector<V3>> Rings;
            for (int K = 0; K <= 260; ++K)
            {
                std::vector<V3> Rg;
                for (int J = 0; J <= 4; ++J) Rg.push_back(Surface(K / 260.0, Lerp(From, To, J / 4.0), 0.0, nullptr));
                Rings.push_back(Rg);
            }
            Out.Loft(Skin[static_cast<std::size_t>(B)], Rings, false);
        }
        const Material& Moonlit = Skin[3];  // the flank's silver, for the face

        // the face: roughly humanoid, soft, never quite resolved; a brow, the bridge of a nose, cheeks, the closed mouth
        const V3 Face{10.4, 0.0, 13.8};
        const double Deepness = 3.9, Wide = 5.4, Tall = 5.2;
        FrontCap(Out, Moonlit, Face, Tall, Wide, Deepness, 20);
        const auto OnFace = [&](const double Y, const double Z, const double Lift)
        {
            const double Q = 1.0 - (Y / Wide) * (Y / Wide) - ((Z - Face.Z) / Tall) * ((Z - Face.Z) / Tall);
            return V3{Face.X + Deepness * std::sqrt(std::max(Q, 0.0)) + Lift, Y, Z};
        };
        // the features hint and do not resolve: only the bridge of a nose in her own skin and the line of the wide closed
        // mouth
        for (int K = 0; K < 6; ++K)
            Out.Tube(Moonlit, OnFace(0.0, 15.2 - 0.3 * K, -0.35 + 0.05 * K), OnFace(0.0, 14.9 - 0.3 * K, -0.3 + 0.05 * K), 0.5 + 0.06 * K, 0.56 + 0.06 * K, 12);
        for (int K = 0; K < 10; ++K)
        {
            const double Y0 = -3.0 + 6.0 * K / 10.0, Y1 = -3.0 + 6.0 * (K + 1) / 10.0;
            const auto Fall = [](const double Y) { return -0.18 * (Y / 3.0) * (Y / 3.0); };
            Out.Tube(Skin[5], OnFace(Y0, 12.0 + Fall(Y0), -0.08), OnFace(Y1, 12.0 + Fall(Y1), -0.08), 0.06, 0.06, 6);
        }

        // eight eyes, two metres across: a row of four along either side of the head, the foremost the largest; each a
        // glossy dark dome with a pale, softly lit iris (they are kind) and a dark pupil
        Material Iris = Flesh("M_Art_Havfrue_Iris", 0.78, 0.8, 0.66, 0.15);
        Iris.Emissive = {0.7, 0.74, 0.68};
        Iris.EmissiveStrength = 1.2;
        const Material Pupil = Flesh("M_Art_Havfrue_Pupil", 0.01, 0.015, 0.02, 0.05);
        for (const double A : {0.42, Pi - 0.42})
            for (int K = 0; K < 4; ++K)
            {
                const double S = (14.8 - 0.75 * K) / Last;
                V3 N;
                const V3 At = Surface(S, A, 0.0, &N);
                const double Radius = 1.08 - 0.07 * K;
                const double Yaw = Atan2(N.Y, N.X), Pitch = Atan2(N.Z, std::sqrt(N.X * N.X + N.Y * N.Y));
                Out.Push(Xf::Translate(At - N * 0.12) * Xf::RotateZ(Yaw) * Xf::RotateY(-Pitch));
                FrontCap(Out, Eye, {0, 0, 0}, Radius, Radius, Radius * 0.45, 18);
                FrontCap(Out, Iris, {0, 0, 0}, Radius * 0.62, Radius * 0.62, Radius * 0.475, 18);
                FrontCap(Out, Pupil, {0, 0, 0}, Radius * 0.26, Radius * 0.26, Radius * 0.49, 12);
                Out.Pop();
            }

        // bioluminescence: lights along each flank's line and freckled about the head; a soft frill down the back
        for (int K = 0; K < 420; ++K)
        {
            const double S = R.Range(0.03, 0.88), Line = K % 2 ? Pi : 0.0, A = Line + R.Range(-0.32, 0.32) + (K % 5 == 0 ? (K % 2 ? 0.6 : -0.6) : 0.0);
            V3 N;
            const V3 At = Surface(S, A, 0.0, &N);
            const double Size = (0.06 + 0.035 * std::sqrt(Spine[static_cast<std::size_t>(S * Last)].W)) * R.Range(0.6, 1.5);
            Ellipsoid(Out, Glow, At + N * 0.01, Size, Size, Size * 0.5, 6);
        }
        for (int K = 0; K < 26; ++K)
        {
            const double S = R.Range(12.6, 15.4) / Last, A = R.Range(0.2, Pi - 0.2);
            V3 N;
            const V3 At = Surface(S, A, 0.0, &N);
            Ellipsoid(Out, Glow, At + N * 0.01, 0.07, 0.07, 0.04, 6);
        }
        for (int K = 0; K < 110; ++K)
        {
            const double S0 = 0.04 + 0.78 * K / 110.0, S1 = 0.04 + 0.78 * (K + 1) / 110.0;
            V3 N0, N1;
            const V3 B0 = Surface(S0, Pi / 2, -0.15, &N0), B1 = Surface(S1, Pi / 2, -0.15, &N1);
            const double H0 = 0.6 + 1.6 * std::abs(Sin(S0 * 60.0)), H1 = 0.6 + 1.6 * std::abs(Sin(S1 * 60.0));
            Out.Quad(Frill, B0, B1, B1 + N1 * H1, B0 + N0 * H0, true);
        }

        // whale flippers below the water, and the tail's fluke
        for (const double Sd : {-1.0, 1.0})
        {
            V3 N;
            const V3 Root = Surface(9.4 / Last, Sd > 0 ? Pi : 0.0, -0.6, &N);
            const double Yaw = Atan2(Sd * 1.0, -0.55);
            Out.Push(Xf::Translate(Root) * Xf::RotateZ(Yaw) * Xf::RotateY(0.35));
            Ellipsoid(Out, Skin[3], {11.0, 0.0, 0.0}, 11.0, 2.4, 0.55, 14);
            Out.Pop();
        }
        {
            const V3 Tip = Spine[0].P, Dir = Normalize(Spine[0].P - Spine[1].P);
            const double Heading = Atan2(Dir.Y, Dir.X);
            for (const double Sd : {-1.0, 1.0})
            {
                Out.Push(Xf::Translate(Tip) * Xf::RotateZ(Heading + Sd * 0.95) * Xf::RotateY(0.25));
                Ellipsoid(Out, Skin[6], {6.5, 0.0, 0.0}, 7.0, 3.0, 0.5, 14);
                Out.Pop();
            }
        }

        // the harpoon scars of 1847: long, pale, unhealed, on her left flank (A = pi) and down her tail
        const double Scars[][3] = {{0.53, 0.6, Pi - 0.2}, {0.54, 0.62, Pi + 0.05}, {0.56, 0.63, Pi + 0.3}, {0.07, 0.14, Pi - 0.1}, {0.09, 0.15, Pi + 0.25}};
        for (const auto& Sc : Scars)
        {
            V3 Prev = Surface(Sc[0], Sc[2], 0.05, nullptr);
            for (int Step = 1; Step <= 10; ++Step)
            {
                const double S = Lerp(Sc[0], Sc[1], Step / 10.0), A = Sc[2] + 0.06 * Sin(Step * 1.3);
                const V3 Next = Surface(S, A, 0.05, nullptr);
                const double Width = 0.32 * Sin(Pi * (Step - 0.5) / 10.0) + 0.06;
                Out.Tube(Scar, Prev, Next, Width, Width, 7);
                Prev = Next;
            }
        }
        return Out;
    }

    void Kit::BuildCreatureModels()
    {
        // Forged in Blender instead (Assets/Art/Creatures/SM_Boss_<Name>/; owner's decision 2026-11-11): the Jaw of the Mire,
        // the Jungle Warden, the Ashen Wyrm, the Caldera Titan.
        Emit("SM_Art_Creature_Sturmkralle", WriteGltf(BuildSturmkralle(), "Dark Arisen art kit (creatures)"));
        Emit("SM_Art_Creature_HavfrueModor", WriteGltf(BuildHavfrueModor(), "Dark Arisen art kit (creatures)"));
    }
}
