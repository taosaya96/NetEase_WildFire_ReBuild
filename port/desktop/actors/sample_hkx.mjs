// Build-only adapter to the project's local HKX reader. No browser, renderer,
// service, additional module installation or animation editing is involved.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';

const loader = name => import(pathToFileURL(join(process.argv[2], name)));
const {readSkeleton, readNativeClip} = await loader('hkx_player.js');
const {sampleSpline} = await loader('hkx.js');
const input = JSON.parse(readFileSync(0, 'utf8'));
const {skeleton} = readSkeleton(Buffer.from(input.skeleton, 'base64'), input.actor);
const clip = readNativeClip(Buffer.from(input.clip, 'base64'), skeleton, input.name);
const animation = clip.decoded.animation;
const length = animation.numFrames;
if (!(length >= 2 && length < 4096 &&
      Math.abs((length-1)*animation.frameDuration-clip.duration) < 0.0001)) {
    throw Error('Unexpected HKX frame spacing');
}
const tracks = new Map(clip.indices.map((bone, track) => [bone, track]));
if (tracks.size !== clip.indices.length) throw Error('Repeated HKX binding');
const channels = [];
for (const [index, bone] of skeleton.bones.entries()) {
    const name = bone.name;
    if (!Object.hasOwn(input.parents, name)) continue;
    const parent = skeleton.parentIndices[index];
    const expected = parent < 0 ? 'Scene Root' : skeleton.bones[parent].name;
    if (input.parents[name] !== expected) throw Error('Mismatched HKX parent for ' + name);
    const track = tracks.get(index);
    const channel = {name, track, keys: []};
    if (track === undefined) {
        // A missing curve denotes the skeleton's own local reference pose.
        const pose = skeleton.referencePose[index];
        const weights = pose.slice(4,8);
        const length = Math.hypot(...weights);
        channel.keys.push([...pose.slice(8,11), ...pose.slice(0,3), ...weights.map(v => v/length)]);
    }
    channels.push(channel);
}
for (let frame = 0; frame < length; ++frame) {
    const pose = sampleSpline(clip.decoded, Math.min(clip.duration,frame*animation.frameDuration));
    for (const channel of channels) {
        if (channel.track === undefined) continue;
        const key = pose[channel.track];
        channel.keys.push([...key.scale, ...key.position, ...key.quaternion]);
    }
}
process.stdout.write(JSON.stringify({channels, length, duration:clip.duration, sourceTracks:tracks.size}));
