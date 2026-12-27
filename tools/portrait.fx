// Forward preview for the original X9 skinned outfit. Scene effects are unchanged.
#include "stdinclude.fxh"
#include "normalmap_specmap.fxh"
#include "skinned_effect_include.fxh"
#include "normalmap_2_0.fxh"
#ifdef WF_ARMOR
#include "wf_armor.fxh"
#endif

float4 portrait(OutputNormalMap i, uniform bool alphaTest) : COLOR0
{
    float4 base = tex2D(diffuseSampler, i.tc.xy);
    if (alphaTest) clip(base.a - alphaReference / 255.0);

    // ATI2 (BC5) contains only the two tangent-space slopes.
    float2 xy = tex2D(normalSampler, i.tc.xy).rg * 2 - 1;
    // Reject samples outside the unit disk (flat invalid samples at UV seams).
    // The neutral tangent normal preserves the interpolated mesh normal.
    xy *= step(dot(xy, xy), 1.001);
    float3 local = float3(xy, sqrt(saturate(1 - dot(xy, xy))));
    float3 n = normalize(mul(local, float3x3(i.tangent, i.binormal, i.normal)));
    float3 v = normalize(g_cameraPos.xyz - i.worldPos.xyz);
    // X9 mask channels: gloss, metalness and ambient occlusion. The OSE
    // specular sampler is only a binding slot, not a single specular value.
    float3 mask = tex2D(specularSampler, i.tc.xy).rgb;
    float roughness = clamp(1 - mask.r, .02, .96);
    float metal = saturate(mask.g);
    float3 albedo = base.rgb * base.rgb;
    // Soft portrait lighting, with the original body shadow tint.
    float3 key = normalize(float3(-.48, .78, .64));
    float nl = dot(n, key);
    float nv = saturate(dot(n, v));
    float wrap = smoothstep(-.44, .91, nl);
    float3 fill = float3(.455, .425, .43) + .23 * nv;
    float3 light = fill + float3(.72, .685, .65) * wrap + .10 * saturate(sunDiffuseTerm(n));
    float3 shade = lerp(float3(.60,.40,.40), 1, .68 + .32 * wrap);
    float3 color = albedo * light * shade * lerp(.67, 1, mask.b);
    float3 h = normalize(key + v);
    float spec = pow(saturate(dot(h, n)), lerp(88, 8, roughness));
    float3 f0 = lerp(float3(.06,.06,.06), albedo, metal);
    color += f0 * spec * (.13 + .76 * mask.r) * saturate(nl);
    float rim = pow(1.0 - nv, 3) * saturate(.34 - .68*n.x + .38*n.y);
    color += rim * float3(.025,.045,.072) * (.55 + mask.r);
    float3 result = sqrt(saturate(color));
#ifdef WF_ARMOR
    // Use original G coverage. Skin, fabric and hair keep the portrait response.
    result = lerp(result, armorLighting(base.rgb, mask, n, v), metal);
#endif
    return float4(result, base.a);
}

PixelShader portraitPS[] = {
    compile ps_3_0 portrait(false),
    compile ps_3_0 portrait(true)
};
BW_COLOR_TECHNIQUE(true, true)
{
    pass P0
    {
        BW_BLENDING_SOLID
        BW_CULL_DOUBLESIDED
        BW_FOG
        SRGBWriteEnable = FALSE;
        VertexShader = compile vs_3_0 vs_main_2_0();
        PixelShader = portraitPS[alphaTestEnable];
    }
}
