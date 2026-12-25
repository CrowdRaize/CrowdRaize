import { FaceLandmarker, FilesetResolver, type NormalizedLandmark } from "@mediapipe/tasks-vision";
import model from "@/assets/mediapipe/face_landmarker.task?url";

export async function createFaceLandmarker() {
  const simd = await FilesetResolver.isSimdSupported();
  // The runtime loads a classic script and a WASM binary. Vite emits both as static assets.
  const files = simd ? {
    wasmLoaderPath: new URL("../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.js", import.meta.url).href,
    wasmBinaryPath: new URL("../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.wasm", import.meta.url).href,
  } : {
    wasmLoaderPath: new URL("../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.js", import.meta.url).href,
    wasmBinaryPath: new URL("../../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.wasm", import.meta.url).href,
  };
  return FaceLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: model },
    runningMode: "VIDEO",
    numFaces: 2,
  });
}

/** Signed nose displacement along the eye line, measured in eye widths in the mirrored preview. */
export function mirroredHeadTurn(faces: NormalizedLandmark[][], videoAspectRatio: number): number | null {
  if (faces.length !== 1) return null;

  // MediaPipe Face Mesh indices for the nose tip and outer eye corners.
  const face = faces[0]!;
  const nose = face[1];
  const eyeA = face[33];
  const eyeB = face[263];
  if (!nose || !eyeA || !eyeB) return null;

  const midX = (eyeA.x + eyeB.x) / 2;
  const midY = (eyeA.y + eyeB.y) / 2;
  const dx = eyeB.x - eyeA.x;
  const dy = (eyeB.y - eyeA.y) / videoAspectRatio;
  const eyeWidthSquared = dx * dx + dy * dy;
  if (midX < 0.22 || midX > 0.78 || midY < 0.16 || midY > 0.72 || eyeWidthSquared < 0.05 ** 2) return null;

  // Measuring relative to the eyes removes horizontal translation, scale, and most roll.
  const displacement = ((nose.x - midX) * dx + ((nose.y - midY) / videoAspectRatio) * dy) / eyeWidthSquared;
  return Number.isFinite(displacement) ? -displacement : null; // Raw camera right appears left in the mirrored preview.
}
