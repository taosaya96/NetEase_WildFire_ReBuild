// Metal response for 0003_armor_001 and the metal panels in 0003_body_001.
// SRC: X9 lightonly_skinned_charactor_pbr_new.fxm / .fbi, selPixelShaders.
// The arena assigns AUTO_Char_AmbientMap from spaceparam.settings/Misc/char_env_map.
#if WF_ARMOR_HDR
texture armorEnvironment < bool artistEditable = true; >;
samplerCUBE armorSampler = sampler_state {
    Texture = <armorEnvironment>;
    MinFilter = LINEAR;
    MagFilter = LINEAR;
    MipFilter = LINEAR;
    AddressU = CLAMP;
    AddressV = CLAMP;
    AddressW = CLAMP;
    SRGBTexture = FALSE; // FP16 radiance is linear.
};
#endif

float3 armorLighting(float3 base, float3 mask, float3 n, float3 v)
{
    float rough = clamp(1.0 - mask.r, .02, .96);
    // Coverage is applied once in portrait.fx, after the two materials are shaded.
    const float metal = .999;
    float3 albedo = pow(max(base, 0), 2.2);
    float3 diffuse = albedo * (1.0 - metal);
    float3 f0 = lerp(.06, albedo, metal);
    float nv = saturate(dot(n, v));
    float3 r = reflect(-v, n);
#if WF_ARMOR_HDR
    // This cubemap has nine authored levels. Preserve the X9 gloss-to-LOD curve.
    float lod = 7.0 * pow(rough, .6);
    float3 radiance = texCUBElod(armorSampler, float4(r, lod)).rgb;
#else
    // A local-only project may have no optional probe. Use a broad sky and floor.
    float3 radiance = lerp(float3(.075,.06,.06), float3(.45,.48,.57), saturate(r.y));
#endif
    // Split-sum environment BRDF, with the same roughness domain as the source.
    float4 fit = rough * float4(-1, -.0275, -.572, .022) + float4(1, .0425, 1.04, -.04);
    float a004 = min(fit.x * fit.x, exp2(-9.28 * nv)) * fit.x + fit.y;
    float2 ab = float2(-1.04, 1.04) * a004 + fit.zw;
    float3 indirect = radiance * (f0 * ab.x + ab.y);

    // The OSE portrait rig supplies a soft key in place of the X9 light list.
    float3 key = normalize(float3(-.48, .78, .64));
    float3 h = normalize(key + v);
    float nl = saturate(dot(n, key));
    float nh = saturate(dot(n, h));
    float vh = saturate(dot(v, h));
    float a = rough * rough;
    float denom = nh * nh * (a * a - 1.0) + 1.0;
    float d = a * a / max(3.14159265 * denom * denom, 1e-6);
    float k = .5 * a;
    float vis = .25 / max(lerp(nl, 1, k) * lerp(nv, 1, k), 1e-4);
    float3 f = lerp(f0, 1, pow(1 - vh, 5));
    float3 direct = (diffuse + f * (d * vis)) * nl * (float3(249,237,227) / 255.0);
    // Practice sky2.xml at 21.5h, plus the character shader's rimLightColor.
    float3 rim = float3(.098,.098,.1804) * pow(1 - nv, 4) * saturate(.6 + .4*n.y);
    float3 rgb = (indirect + diffuse * (float3(60,60,70)/255.0)) * mask.b + direct + rim;
    // Retain contrast in the SDR preview without clipping the probe's HDR peaks.
    return pow(saturate(1 - exp2(-1.7 * rgb)), 1.0/2.2);
}
