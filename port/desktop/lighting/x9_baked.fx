// SRC: shaders/std_effects/x9/lightonly_normalmap_bake_gi{,_cube,_pbr}.fxm
// and OSE shaders/std_effects/{normalmap_2_0,lightonly,uv}.fxh.
// The overlay already applies uvTransform to TEXCOORD1. Do not apply it here.
#define DUAL_UV 1

#if BW_DEFERRED_SHADING
    // Keep the stock deferred G-buffer, shadow and reflection passes.
    #if X9_BUMPED
        #include "normalmap_specmap.fx"
    #else
        #include "lightonly.fx"
    #endif
#else
    #include "stdinclude.fxh"
    #include "unskinned_effect_include.fxh"
    #if X9_BUMPED
        #include "normalmap_specmap.fxh"
        #include "normalmap_2_0.fxh"
        #define X9_VERTEX OutputNormalMap
    #else
        #include "lightonly.fxh"
        #define X9_VERTEX OutputDiffuseLighting
    #endif

    // Explicit sRGB decoding keeps the effect independent of D3D9 format
    // support for sRGB reads and of SRGBWRITEENABLE in the next render pass.
    sampler x9Base = sampler_state {
        Texture = (diffuseMap);
        AddressU = BW_TEX_ADDRESS_MODE;
        AddressV = BW_TEX_ADDRESS_MODE;
        MinFilter = (minMagFilter);
        MagFilter = LINEAR;
        MipFilter = (mipFilter);
        MaxAnisotropy = (maxAnisotropy);
        SRGBTexture = FALSE;
    };
    // The original bakeSampler uses address=3, filter=2 and sRGB=false.
    sampler x9Bake = sampler_state {
        Texture = (diffuseMap2);
        AddressU = CLAMP;
        AddressV = CLAMP;
        MinFilter = LINEAR;
        MagFilter = LINEAR;
        MipFilter = LINEAR;
        SRGBTexture = FALSE;
    };

    float3 x9Linear(float3 encoded) {
        return lerp(encoded / 12.92, pow((encoded + 0.055) / 1.055, 2.4),
                    step(0.04045, encoded));
    }
    float3 x9Display(float3 radiance) {
        radiance = saturate(radiance);
        return lerp(radiance * 12.92, 1.055 * pow(radiance, 1.0 / 2.4) - 0.055,
                    step(0.0031308, radiance));
    }

    float4 x9Colour(X9_VERTEX i, uniform bool alphaTest) : COLOR0 {
        float4 base = tex2D(x9Base, i.tc.xy);
        if (alphaTest) clip(base.a - alphaReference / 255.0);
        // The atlas is baked illumination, not a second albedo or an
        // opacity map. OSE's sun diffuse would light the same surface twice.
        float3 result = x9Linear(base.rgb) * tex2D(x9Bake, i.tc2.xy).rgb;
        #if X9_BUMPED
            float3 n = tex2D(normalSampler, i.tc.xy).xyz * 2 - 1;
            float3x3 tbn = float3x3(i.tangent, i.binormal, i.normal);
            float3 normal = normalize(mul(n,tbn));
            float spec = luminance(x9Linear(tex2D(specularSampler, i.tc.xy).rgb));
            result += spec * g_specularParams.x * sunSpecTerm(normal,
                normalize(g_cameraPos.xyz - i.worldPos.xyz), g_specularParams.y);
        #endif
        return float4(x9Display(result), base.a);
    }

    PixelShader x9ColourPass[] = {
        compile ps_3_0 x9Colour(false),
        compile ps_3_0 x9Colour(true)
    };
    BW_COLOR_TECHNIQUE(X9_BUMPED, false)
    {
        pass P0 {
            BW_BLENDING_SOLID
            BW_CULL_DOUBLESIDED
            BW_FOG
            SRGBWriteEnable = FALSE;
            VertexShader = compile vs_3_0 vs_main_2_0();
            PixelShader = x9ColourPass[alphaTestEnable];
        }
    }
#endif
