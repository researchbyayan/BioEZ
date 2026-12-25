// The shared look of every 3D model: studio lighting, and surfaces that suit each tissue.
// light() runs once per viewer; material() runs once per mesh.
import type * as THREE_NS from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

type Three = typeof THREE_NS;
type Std = THREE_NS.MeshStandardMaterial;

// One baked studio PMREM per WebGLRenderer; reused across model openings and freed when the renderer is disposed.
const studioEnvs = new WeakMap<THREE_NS.WebGLRenderer, THREE_NS.WebGLRenderTarget>();

export function disposeEnvironment(renderer: THREE_NS.WebGLRenderer) {
  const target = studioEnvs.get(renderer);
  if (target) {
    target.dispose();
    studioEnvs.delete(renderer);
  }
}

export function light(THREE: Three, renderer: THREE_NS.WebGLRenderer, scene: THREE_NS.Scene) {
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.94;
  if ('outputColorSpace' in renderer && THREE.SRGBColorSpace && renderer.outputColorSpace !== THREE.SRGBColorSpace) {
    renderer.outputColorSpace = THREE.SRGBColorSpace;
  }

  // Procedural studio environment via RoomEnvironment, compressed and dimmed into
  // a balanced dark-walled studio tent. RoomEnvironment's default front lightboxes
  // emit up to 100 nits on +Z (using MeshStandardMaterial emissive or HDR basic
  // colour), which would blow out front views relative to the back; capping them
  // to gentle ~1.0-2.2 nit softboxes keeps colours rich while giving crisp small
  // wet specular highlights.
  let target = studioEnvs.get(renderer);
  if (!target) {
    const pmrem = new THREE.PMREMGenerator(renderer);
    const envScene = new RoomEnvironment();
    envScene.traverse((o) => {
      const obj = o as unknown as {isLight?: boolean; intensity: number; isMesh?: boolean; material?: Std & {isMeshBasicMaterial?: boolean}};
      if (obj.isLight) {
        obj.intensity *= 0.08;
      } else if (obj.isMesh && obj.material) {
        const m = obj.material;
        if (m.emissive && (m.emissive.r > 0 || m.emissive.g > 0 || m.emissive.b > 0)) {
          const ei = typeof m.emissiveIntensity === 'number' ? m.emissiveIntensity : 1;
          const peak = Math.max(m.emissive.r, m.emissive.g, m.emissive.b) * ei;
          const cap = Math.min(peak * 0.055, 2.0);
          if (peak > 0) m.emissive.multiplyScalar(cap / peak);
        }
        if (m.isMeshBasicMaterial && m.color) {
          const peak = Math.max(m.color.r, m.color.g, m.color.b);
          if (peak > 1.0) {
            const cap = Math.min(peak * 0.055, 2.0);
            m.color.multiplyScalar(cap / peak);
          } else {
            m.color.multiplyScalar(0.14);
          }
        } else if (m.color) {
          m.color.multiplyScalar(0.14);
        }
      }
    });
    target = pmrem.fromScene(envScene, 0.04);
    envScene.dispose();
    pmrem.dispose();
    studioEnvs.set(renderer, target);
  }
  scene.environment = target.texture;

  // Gentle cool-top / dark-plum-bottom studio fill grounded in #0f0a1a
  const fillHemi = new THREE.HemisphereLight(0xeae6ff, 0x1c1030, 0.46);
  scene.add(fillHemi);

  // Soft warm-white key light from front upper-left of the opening view for clear lighting with soft 3D modelling
  const key = new THREE.DirectionalLight(0xfff5ea, 1.68);
  key.position.set(-1.2, 4.3, 5.2);
  scene.add(key);

  // Subtle near-white studio rim light from rear-right for clean separation without tinting back-lit bone
  const rim = new THREE.DirectionalLight(0xf0eef8, 0.50);
  rim.position.set(2.4, 2.6, -4.6);
  scene.add(rim);
}

// Tissue presets (rendered via one shared MeshStandardMaterial program for fast frame times)
// roughness, envMapIntensity, freq, aniso, bump, colorVar, crevice, fresnel, roughVar, rimWhiten
const PRESETS = {
  cornea_lens: {
    roughness: 0.06,
    envMapIntensity: 0.95,
    freq: 18,
    aniso: 0.0,
    bump: 0.008,
    colorVar: 0.015,
    crevice: 0.04,
    fresnel: 0.12,
    roughVar: 0.01,
    rimWhiten: 0.38,
  },
  membrane: {
    roughness: 0.2,
    envMapIntensity: 0.52,
    freq: 22,
    aniso: 0.0,
    bump: 0.025,
    colorVar: 0.035,
    crevice: 0.08,
    fresnel: 0.09,
    roughVar: 0.03,
    rimWhiten: 0.14,
  },
  plant_wall: {
    roughness: 0.44,
    envMapIntensity: 0.38,
    freq: 28,
    aniso: 0.45,
    bump: 0.055,
    colorVar: 0.06,
    crevice: 0.24,
    fresnel: 0.06,
    roughVar: 0.055,
    rimWhiten: 0.04,
  },
  organelle: {
    roughness: 0.3,
    envMapIntensity: 0.55,
    freq: 32,
    aniso: 0.0,
    bump: 0.048,
    colorVar: 0.06,
    crevice: 0.26,
    fresnel: 0.09,
    roughVar: 0.05,
    rimWhiten: 0.06,
  },
  organelle_granular: {
    roughness: 0.6,
    envMapIntensity: 0.28,
    freq: 44,
    aniso: 0.0,
    bump: 0.068,
    colorVar: 0.07,
    crevice: 0.28,
    fresnel: 0.05,
    roughVar: 0.07,
    rimWhiten: 0.02,
  },
  skin: {
    roughness: 0.64,
    envMapIntensity: 0.26,
    freq: 64,
    aniso: 0.0,
    bump: 0.028,
    colorVar: 0.03,
    crevice: 0.18,
    fresnel: 0.11,
    roughVar: 0.04,
    rimWhiten: 0.04,
  },
  bone: {
    roughness: 0.82,
    envMapIntensity: 0.22,
    freq: 38,
    aniso: 0.22,
    bump: 0.065,
    colorVar: 0.06,
    crevice: 0.36,
    fresnel: 0.02,
    roughVar: 0.07,
    rimWhiten: 0.0,
  },
  bone_spongy: {
    roughness: 0.9,
    envMapIntensity: 0.16,
    freq: 56,
    aniso: 0.0,
    bump: 0.095,
    colorVar: 0.085,
    crevice: 0.42,
    fresnel: 0.015,
    roughVar: 0.08,
    rimWhiten: 0.0,
  },
  cartilage_tendon: {
    roughness: 0.3,
    envMapIntensity: 0.56,
    freq: 34,
    aniso: 0.65,
    bump: 0.032,
    colorVar: 0.04,
    crevice: 0.22,
    fresnel: 0.11,
    roughVar: 0.04,
    rimWhiten: 0.16,
  },
  vessel: {
    roughness: 0.18,
    envMapIntensity: 0.78,
    freq: 40,
    aniso: 0.55,
    bump: 0.036,
    colorVar: 0.05,
    crevice: 0.26,
    fresnel: 0.08,
    roughVar: 0.04,
    rimWhiten: 0.06,
  },
  brain_nerve: {
    roughness: 0.36,
    envMapIntensity: 0.48,
    freq: 38,
    aniso: 0.0,
    bump: 0.052,
    colorVar: 0.06,
    crevice: 0.38,
    fresnel: 0.08,
    roughVar: 0.055,
    rimWhiten: 0.03,
  },
  cardiac_muscle: {
    roughness: 0.26,
    envMapIntensity: 0.62,
    freq: 38,
    aniso: 1.35,
    bump: 0.06,
    colorVar: 0.065,
    crevice: 0.35,
    fresnel: 0.08,
    roughVar: 0.055,
    rimWhiten: 0.03,
  },
  muscle: {
    roughness: 0.52,
    envMapIntensity: 0.3,
    freq: 46,
    aniso: 1.85,
    bump: 0.072,
    colorVar: 0.07,
    crevice: 0.36,
    fresnel: 0.07,
    roughVar: 0.065,
    rimWhiten: 0.02,
  },
  lung_spongy: {
    roughness: 0.48,
    envMapIntensity: 0.38,
    freq: 42,
    aniso: 0.0,
    bump: 0.068,
    colorVar: 0.075,
    crevice: 0.32,
    fresnel: 0.08,
    roughVar: 0.07,
    rimWhiten: 0.03,
  },
  airway: {
    roughness: 0.34,
    envMapIntensity: 0.52,
    freq: 36,
    aniso: 0.5,
    bump: 0.042,
    colorVar: 0.05,
    crevice: 0.28,
    fresnel: 0.08,
    roughVar: 0.045,
    rimWhiten: 0.05,
  },
  organ_glossy: {
    roughness: 0.24,
    envMapIntensity: 0.66,
    freq: 34,
    aniso: 0.0,
    bump: 0.05,
    colorVar: 0.065,
    crevice: 0.32,
    fresnel: 0.08,
    roughVar: 0.055,
    rimWhiten: 0.03,
  },
  organ_soft: {
    roughness: 0.36,
    envMapIntensity: 0.48,
    freq: 34,
    aniso: 0.15,
    bump: 0.055,
    colorVar: 0.065,
    crevice: 0.32,
    fresnel: 0.09,
    roughVar: 0.06,
    rimWhiten: 0.03,
  },
};

const WHOLE_BODY_MODELS = new Set([
  'human-body',
  'human-body-female',
  'human-muscles',
  'human-skeleton',
  'organ-blood-vessels',
]);

function classify(model: string, part: string, base: Std): keyof typeof PRESETS {
  const m = (model || '').toLowerCase();
  const p = (part || '').toLowerCase();

  if (m === 'organ-eye' && /^(cornea|lens|aqueous-humor|vitreous-humor|pupil)$/.test(p)) {
    return 'cornea_lens';
  }
  if (m === 'human-muscles') {
    return p === 'skeleton' ? 'bone' : 'muscle';
  }
  if (p === 'skin') return 'skin';
  if (p === 'cell-wall' || p === 'plasmodesmata') return 'plant_wall';
  if (/membrane|capsule|amnion|conjunctiva|vacuole|vesicles|corneo-scleral|round-window/.test(p)) {
    return 'membrane';
  }
  if (m === 'animal-cell' || m === 'plant-cell' || m === 'bacterium') {
    if (/ribosome|chromatin|nucleoid|plasmid|centriole|pili/.test(p)) {
      return 'organelle_granular';
    }
    return 'organelle';
  }
  if (
    /cartilage|meniscus|tendon|ligament|perichondral|enthesis|fascia|aponeuro|sclera|trachea|carina|umbilical-cord|trabecular/.test(p) ||
    (m.includes('heart') && /valve/.test(p))
  ) {
    return 'cartilage_tendon';
  }
  if (p.includes('spongy-bone')) return 'bone_spongy';
  if (
    m === 'human-skeleton' ||
    m === 'organ-pelvis' ||
    p === 'pelvis' ||
    m === 'organ-knee' ||
    p === 'skeleton' ||
    /bone|osseous|bony|malleus|incus|stapes|skull|vertebra|sacrum|coccyx|ilium|ischium|pubis|femur|tibia|fibula|patella|rib|sternum|clavicle|scapula|humerus|radius|ulna/.test(p)
  ) {
    return 'bone';
  }
  if (
    m === 'organ-blood-vessels' ||
    p === 'blood-vessels' ||
    p === 'coronary' ||
    p === 'schlemms-canal' ||
    /artery|vein|vena|aorta|vessel|vasculature|sinus|celiac-trunk|(?:^|-)ureter(?:$|-)|vas-deferens|(?:^|-)duct(?:$|-)/.test(p)
  ) {
    return 'vessel';
  }
  if (
    m === 'organ-brain' ||
    m === 'organ-spinal-cord' ||
    p === 'brain' ||
    p === 'spinal-cord' ||
    /nerve|optic-disc|retina|macula|fovea|chiasm/.test(p)
  ) {
    return 'brain_nerve';
  }
  if (m === 'organ-heart' || m === 'human-heart' || p === 'heart') {
    return 'cardiac_muscle';
  }
  if (p === 'muscles' || /muscle|(?:^|-)diaphragm(?:$|-)|sphincter|fibromuscular/.test(p)) {
    return 'muscle';
  }
  if (m === 'organ-lungs' || p === 'lungs') {
    if (/bronch/.test(p) && !/bronchopulmonary/.test(p)) return 'airway';
    return 'lung_spongy';
  }
  if (base && base.opacity < 0.72) {
    return 'membrane';
  }
  if (
    m === 'organ-liver' ||
    m === 'organ-spleen' ||
    m === 'organ-kidney' ||
    m === 'organ-placenta' ||
    p === 'liver' ||
    p === 'kidneys' ||
    /choroid|iris|ciliary-body|ciliary-processes/.test(p)
  ) {
    return 'organ_glossy';
  }
  return 'organ_soft';
}

const VERT_PARS = /* glsl */ `
varying vec3 vBioPos;
`;

const VERT_BODY = /* glsl */ `
vBioPos = transformed;
`;

const FRAG_PARS = /* glsl */ `
uniform vec3 uBioScale; // anisotropic frequency / size
uniform vec4 uBioNoise; // x: bumpAmp, y: colorVar, z: roughVar, w: rimWhiten
uniform vec4 uBioShade; // x: creviceAmp, y: fresnelAmp, z: 1/size, w: 1/(freq*bodyMul)
varying vec3 vBioPos;
`;

const FRAG_COLOR = /* glsl */ `
// Lean 3D object-space skewed gyroid (organic cellular/fibrous relief, zero UVs)
vec3 bioP = vBioPos * uBioScale;
vec3 bioQ = vec3(
  bioP.x * 0.80 - bioP.y * 0.48 + bioP.z * 0.36,
  bioP.x * 0.60 + bioP.y * 0.64 - bioP.z * 0.48,
  bioP.y * 0.60 + bioP.z * 0.80
);
float bioVal = dot(sin(bioQ), cos(bioQ.yzx)) * 0.66;

// Subtle organic tonal variation preserving base hue
diffuseColor.rgb *= (1.0 + clamp(bioVal * uBioNoise.y, -0.14, 0.14));
`;

const FRAG_ROUGH = /* glsl */ `
roughnessFactor = clamp(roughnessFactor + bioVal * uBioNoise.z, 0.04, 0.98);
`;

const FRAG_NORMAL = /* glsl */ `
// Shared size-normalized screen-space derivatives (scale-invariant across all 31 model sizes & zooms)
vec3 bioDPdx = dFdx(-vViewPosition) * uBioShade.z;
vec3 bioDPdy = dFdy(-vViewPosition) * uBioShade.z;
vec3 bioVDir = normalize(vViewPosition);

// Curvature-based crevice darkening (saturated shadow deepening, never muddy)
#ifndef FLAT_SHADED
{
  float bioKx = dot(dFdx(vNormal), bioDPdx) / max(dot(bioDPdx, bioDPdx), 1e-12);
  float bioKy = dot(dFdy(vNormal), bioDPdy) / max(dot(bioDPdy, bioDPdy), 1e-12);
  float bioCurv = (bioKx + bioKy) * faceDirection * 0.015;
  float bioNdotV0 = abs(dot(normal, bioVDir));
  float bioCurvSoft = (bioCurv / (1.0 + abs(bioCurv))) * smoothstep(0.08, 0.30, bioNdotV0);
  float bioDark = clamp(-bioCurvSoft, 0.0, 1.0) * uBioShade.x;
  float bioLift = clamp(bioCurvSoft, 0.0, 1.0) * (uBioShade.x * 0.14);
  vec3 bioCreviceTint = mix(vec3(1.0), 0.36 + 0.64 * clamp(diffuseColor.rgb, 0.0, 1.0), bioDark);
  diffuseColor.rgb = diffuseColor.rgb * bioCreviceTint * (1.0 - bioDark * 0.42 + bioLift);
}
#endif

// Scale-invariant Mikkelsen surface bump perturbation
{
  vec3 bioR1 = cross(bioDPdy, normal);
  vec3 bioR2 = cross(normal, bioDPdx);
  float bioDet = dot(bioDPdx, bioR1);
  if (abs(bioDet) > 1e-12) {
    vec3 bioSurfGrad = sign(bioDet) * (dFdx(bioVal) * bioR1 + dFdy(bioVal) * bioR2);
    vec3 bioBump = clamp((bioSurfGrad / abs(bioDet)) * uBioShade.w, vec3(-1.8), vec3(1.8));
    normal = normalize(normal - bioBump * uBioNoise.x);
  }
}
`;

const FRAG_FRESNEL = /* glsl */ `
{
  float bioF = 1.0 - clamp(abs(dot(normal, bioVDir)), 0.0, 1.0);
  float bioFres = bioF * bioF * bioF * uBioShade.y;
  vec3 bioRimCol = mix(diffuseColor.rgb, vec3(1.0), uBioNoise.w);
  outgoingLight += bioRimCol * bioFres;
}
`;

const PROGRAM_CACHE_KEY = () => 'bioez-std-v7';

export function material(THREE: Three, { model, part, base, size }: { model: string; part: string; base: Std; size: number }): Std {
  const kind = classify(model, part, base);
  const p = PRESETS[kind];
  const safeSize = Math.max(size || 1, 1e-4);

  const bodyMul = WHOLE_BODY_MODELS.has(model) ? 2.2 : 1.0;
  const f = (p.freq * bodyMul) / safeSize;
  const sx = f * (1.0 + p.aniso);
  const sy = f / (1.0 + p.aniso * 0.65);

  const opts: THREE_NS.MeshStandardMaterialParameters = {
    color: base.color.clone(),
    emissive: base.emissive ? base.emissive.clone() : new THREE.Color(0x000000),
    emissiveIntensity: base.emissiveIntensity ?? 1,
    opacity: base.opacity,
    transparent: base.transparent || base.opacity < 0.999,
    side: base.side,
    depthWrite: base.depthWrite,
    roughness: p.roughness,
    metalness: 0.0,
    envMapIntensity: p.envMapIntensity,
  };

  if (base.vertexColors) opts.vertexColors = true;
  if (base.alphaTest) opts.alphaTest = base.alphaTest;

  const mat = new THREE.MeshStandardMaterial(opts);
  mat.customProgramCacheKey = PROGRAM_CACHE_KEY;

  const uBioScale = { value: new THREE.Vector3(sx, sy, sx) };
  const uBioNoise = { value: new THREE.Vector4(p.bump, p.colorVar, p.roughVar, p.rimWhiten) };
  const uBioShade = { value: new THREE.Vector4(p.crevice, p.fresnel, 1.0 / safeSize, 1.0 / (p.freq * bodyMul)) };

  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uBioScale = uBioScale;
    shader.uniforms.uBioNoise = uBioNoise;
    shader.uniforms.uBioShade = uBioShade;

    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', `#include <common>\n${VERT_PARS}`)
      .replace('#include <begin_vertex>', `#include <begin_vertex>\n${VERT_BODY}`);

    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', `#include <common>\n${FRAG_PARS}`)
      .replace('#include <color_fragment>', `#include <color_fragment>\n${FRAG_COLOR}`)
      .replace('#include <roughnessmap_fragment>', `#include <roughnessmap_fragment>\n${FRAG_ROUGH}`)
      .replace('#include <normal_fragment_maps>', `#include <normal_fragment_maps>\n${FRAG_NORMAL}`)
      .replace('#include <opaque_fragment>', `${FRAG_FRESNEL}\n#include <opaque_fragment>`);
  };

  return mat;
}
