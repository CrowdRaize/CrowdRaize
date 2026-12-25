import { AlertCircle, ArrowLeft, ArrowRight, Camera, Check, CheckCircle2, Loader2, RotateCcw, UserCheck } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FaceLandmarker } from "@mediapipe/tasks-vision";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import type { FileState } from "./Bits";

export type LivenessStep = "centering" | "turn_left" | "turn_right" | "hold_straight" | "verified";

type CameraStatus = "starting" | "live" | "captured" | "error";

const FRAME_INTERVAL_MS = 85;
const LOST_FACE_MS = 600;
const TURN_THRESHOLD = 0.13;
const NEUTRAL_TOLERANCE = 0.075;

const STEPS: LivenessStep[] = ["centering", "turn_left", "turn_right", "hold_straight", "verified"];
const TRACKING_ERROR = "Face tracking could not start. Retry the camera to restart the selfie check.";

function cameraErrorMessage(err: unknown): string {
  if (err instanceof DOMException) {
    if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
      return "Camera access was denied. Allow camera permissions in your browser settings and retry.";
    }
    if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
      return "No camera was found on this device. Connect a webcam or switch to a device with a camera.";
    }
    if (err.name === "NotReadableError" || err.name === "TrackStartError") {
      return "Your camera is currently in use by another application. Close it and retry.";
    }
  }
  return "Could not start the camera. Check permissions and try again.";
}

const STEP_COPY: Record<LivenessStep, { title: string; detail: string }> = {
  centering: { title: "Center your face", detail: "Look straight at the camera and keep your face inside the oval." },
  turn_left: { title: "Turn head left", detail: "Keep your shoulders still. Slowly turn your nose toward the left side of the preview and pause." },
  turn_right: { title: "Turn head right", detail: "Slowly turn your nose toward the right side of the preview and pause." },
  hold_straight: { title: "Hold your ID & look straight", detail: "Center your face and hold your photo ID clearly beside it." },
  verified: { title: "Head-movement check complete", detail: "Keep your face and ID steady in the frame, then take your selfie." },
};

export function SelfieCapture({
  label,
  hint,
  className,
  state,
  onCapture,
  onRetake,
  disabled,
}: {
  label: string;
  hint: string;
  className?: string;
  state: FileState;
  onCapture: (file: File) => void;
  onRetake: () => void;
  disabled?: boolean;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const trackerRef = useRef<Awaited<typeof import("../facePose")> | null>(null);
  const detectorRef = useRef<FaceLandmarker | null>(null);
  const cameraAttemptRef = useRef(0);
  const verifiedFrameRef = useRef(-Infinity);
  const previewUrlRef = useRef<string | null>(null);

  const [cameraStatus, setCameraStatus] = useState<CameraStatus>("starting");
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [liveness, setLiveness] = useState<LivenessStep>("centering");
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [capturing, setCapturing] = useState(false);

  const stopTracks = useCallback(() => {
    cameraAttemptRef.current++;
    verifiedFrameRef.current = -Infinity;
    detectorRef.current?.close();
    detectorRef.current = null;
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) track.stop();
      streamRef.current = null;
    }
    if (videoRef.current) videoRef.current.srcObject = null;
  }, []);

  const startCamera = useCallback(async () => {
    stopTracks();
    const attempt = cameraAttemptRef.current;
    setLiveness("centering");
    setCameraError(null);
    setCameraStatus("starting");

    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraStatus("error");
      setCameraError("Live camera capture is not supported in this browser.");
      return;
    }

    try {
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false,
        });
      } catch (err) {
        if (!(err instanceof DOMException) || !["OverconstrainedError", "NotFoundError"].includes(err.name)) throw err;
        if (attempt !== cameraAttemptRef.current) return;
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" }, audio: false });
      }
      if (attempt !== cameraAttemptRef.current) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      streamRef.current = stream;
    } catch (err) {
      if (attempt !== cameraAttemptRef.current) return;
      setCameraStatus("error");
      setCameraError(cameraErrorMessage(err));
      return;
    }

    try {
      const tracker = await import("../facePose");
      if (attempt !== cameraAttemptRef.current) return;
      const detector = await tracker.createFaceLandmarker();
      if (attempt !== cameraAttemptRef.current) {
        detector.close();
        return;
      }
      trackerRef.current = tracker;
      detectorRef.current = detector;
      setCameraStatus("live");
    } catch {
      if (attempt !== cameraAttemptRef.current) return;
      stopTracks();
      setCameraStatus("error");
      setCameraError(TRACKING_ERROR);
    }
  }, [stopTracks]);

  useEffect(() => {
    if (disabled) return;
    void startCamera();
    return () => {
      stopTracks();
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
        previewUrlRef.current = null;
      }
    };
  }, [disabled, startCamera, stopTracks]);

  useEffect(() => {
    const video = videoRef.current;
    const stream = streamRef.current;
    const tracker = trackerRef.current;
    const detector = detectorRef.current;
    if (disabled || cameraStatus !== "live" || !video || !stream || !tracker || !detector) return;

    video.srcObject = stream;
    void video.play().catch(() => undefined);
    let raf: number;
    let lastTick = -Infinity;
    let lastVideoTime = -1;
    let lastFaceAt = -Infinity;
    let step: LivenessStep = "centering";
    let streak = 0;
    let neutral = 0;

    const moveTo = (next: LivenessStep) => {
      step = next;
      streak = 0;
      setLiveness(next);
    };

    const trackPose = (pose: number | null, now: number) => {
      if (pose === null) {
        streak = 0;
        verifiedFrameRef.current = -Infinity;
        if (step !== "centering" && (step === "verified" || now - lastFaceAt >= LOST_FACE_MS)) moveTo("centering");
        return;
      }
      lastFaceAt = now;

      if (step === "centering") {
        // Calibrate from several consecutive front-facing frames.
        if (Math.abs(pose) > TURN_THRESHOLD) {
          streak = 0;
          return;
        }
        streak++;
        neutral = streak === 1 ? pose : neutral + (pose - neutral) / streak;
        if (streak === 3) moveTo("turn_left");
        return;
      }

      const delta = pose - neutral;
      if (step === "verified") {
        if (Math.abs(delta) <= NEUTRAL_TOLERANCE) {
          verifiedFrameRef.current = now;
        } else {
          verifiedFrameRef.current = -Infinity;
          moveTo("hold_straight");
        }
        return;
      }

      const { matches, next } = step === "turn_left" ? { matches: delta <= -TURN_THRESHOLD, next: "turn_right" } as const
        : step === "turn_right" ? { matches: delta >= TURN_THRESHOLD, next: "hold_straight" } as const
        : { matches: Math.abs(delta) <= NEUTRAL_TOLERANCE, next: "verified" } as const;
      streak = matches ? streak + 1 : 0;
      if (streak >= 2) {
        if (next === "verified") verifiedFrameRef.current = now;
        moveTo(next);
      }
    };

    const tick = () => {
      if (detector !== detectorRef.current) return;
      const now = performance.now();
      if (now - lastTick >= FRAME_INTERVAL_MS) {
        lastTick = now;
        const videoTime = video.currentTime;
        if (video.readyState >= 2 && video.videoWidth > 0 && video.videoHeight > 0 && videoTime !== lastVideoTime) {
          lastVideoTime = videoTime;
          try {
            const { faceLandmarks } = detector.detectForVideo(video, now);
            trackPose(tracker.mirroredHeadTurn(faceLandmarks, video.videoWidth / video.videoHeight), now);
          } catch {
            stopTracks();
            setCameraError("Face tracking stopped. Retry the camera to restart the selfie check.");
            setCameraStatus("error");
            return;
          }
        } else if (now - lastFaceAt >= LOST_FACE_MS) {
          trackPose(null, now);
        }
      }
      raf = requestAnimationFrame(tick);
    };

    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [cameraStatus, disabled, stopTracks]);

  async function takePhoto() {
    const video = videoRef.current;
    if (!video || liveness !== "verified" || capturing || performance.now() - verifiedFrameRef.current >= LOST_FACE_MS) return;
    const attempt = cameraAttemptRef.current;
    setCapturing(true);
    try {
      const w = video.videoWidth || 640;
      const h = video.videoHeight || 480;
      const out = document.createElement("canvas");
      out.width = w;
      out.height = h;
      const ctx = out.getContext("2d");
      if (!ctx) throw new Error("Canvas context unavailable.");
      ctx.save();
      ctx.translate(w, 0);
      ctx.scale(-1, 1);
      ctx.drawImage(video, 0, 0, w, h);
      ctx.restore();

      const blob = await new Promise<Blob | null>((resolve) => out.toBlob(resolve, "image/jpeg", 0.92));
      const finalBlob = blob ?? (await new Promise<Blob | null>((resolve) => out.toBlob(resolve, "image/png")));
      if (attempt !== cameraAttemptRef.current) return;
      if (!finalBlob) throw new Error("Could not capture selfie image.");
      const ext = finalBlob.type === "image/png" ? "png" : "jpg";
      const file = new File([finalBlob], `selfie.${ext}`, { type: finalBlob.type || "image/jpeg" });

      if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
      const url = URL.createObjectURL(file);
      previewUrlRef.current = url;
      setPreviewUrl(url);
      setCameraStatus("captured");
      stopTracks();
      onCapture(file);
    } finally {
      setCapturing(false);
    }
  }

  function handleRetake() {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
    setPreviewUrl(null);
    onRetake();
    void startCamera();
  }

  const copy = STEP_COPY[liveness];
  const progress = STEPS.indexOf(liveness);
  const leftVerified = progress >= 2;
  const rightVerified = progress >= 3;
  const canCapture = cameraStatus === "live" && liveness === "verified" && !disabled && !state.busy;

  return (
    <div className={cn("flex flex-col gap-4 rounded-md border border-outline-variant bg-surface p-4", className)}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="font-title text-title-md">{label}</p>
          <p className="text-body-sm text-on-surface-muted">{hint}</p>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-outline-variant bg-surface-card px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted">
          <Camera className="h-3.5 w-3.5" aria-hidden="true" /> Live camera only
        </span>
      </div>

      {cameraStatus === "error" && (
        <Alert title="Camera required for live selfie">
          <p>{cameraError}</p>
          <Button type="button" variant="secondary" className="mt-2 w-auto" onClick={() => void startCamera()}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" /> Retry camera
          </Button>
        </Alert>
      )}

      {cameraStatus !== "error" && cameraStatus !== "captured" && (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <div className="relative mx-auto w-full max-w-md overflow-hidden rounded-md border border-outline-variant bg-deep-navy/95 aspect-[4/3]">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              aria-label="Live selfie camera preview"
              className="h-full w-full scale-x-[-1] object-contain"
            />
            {/* Oval face & ID framing guide */}
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-4" aria-hidden="true">
              <div
                className={cn(
                  "h-[76%] w-[56%] rounded-full border-2 border-dashed transition-colors motion-reduce:transition-none",
                  liveness === "verified" ? "border-[#19A89A]" : "border-white/80",
                )}
              />
            </div>
            {cameraStatus === "starting" && (
              <div role="status" className="absolute inset-0 flex items-center justify-center bg-deep-navy/80 text-white text-body-sm">
                <Loader2 className="mr-2 h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" /> Starting camera and face tracking...
              </div>
            )}
          </div>

          <div className="flex flex-col gap-3">
            <div className="rounded-md border border-outline-variant bg-surface-card p-3">
              <div role="status" aria-live="polite" className="flex items-start justify-between gap-gutter-sm">
                <div>
                  <p className="font-label text-label-lg text-on-surface">{copy.title}</p>
                  <p className="text-body-sm text-on-surface-muted">{copy.detail}</p>
                </div>
                <span className="tabular-nums font-label text-label-sm text-on-surface-muted">
                  {progress}/4
                </span>
              </div>

              <ul className="mt-3 grid grid-cols-1 gap-1.5 text-body-sm sm:grid-cols-3 lg:grid-cols-1">
                <li className={cn("flex items-center gap-1.5 rounded border px-2.5 py-1.5", progress > 0 ? "border-[#19A89A]/40 bg-[#19A89A]/10 text-[#006A61]" : "border-outline-variant text-on-surface-muted")}>
                  {progress > 0 ? <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /> : <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />}
                  <span>Face centered</span>
                </li>
                <li className={cn("flex items-center gap-1.5 rounded border px-2.5 py-1.5", leftVerified ? "border-[#19A89A]/40 bg-[#19A89A]/10 text-[#006A61]" : "border-outline-variant text-on-surface-muted")}>
                  {leftVerified ? <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /> : <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden="true" />}
                  <span>{leftVerified ? "Left movement verified" : "Turn head left"}</span>
                </li>
                <li className={cn("flex items-center gap-1.5 rounded border px-2.5 py-1.5", rightVerified ? "border-[#19A89A]/40 bg-[#19A89A]/10 text-[#006A61]" : "border-outline-variant text-on-surface-muted")}>
                  {rightVerified ? <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /> : <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />}
                  <span>{rightVerified ? "Right movement verified" : "Turn head right"}</span>
                </li>
              </ul>
            </div>

            <div className="flex flex-wrap items-center gap-gutter-sm">
              <Button type="button" className="w-auto" disabled={!canCapture} loading={capturing} loadingLabel="Capturing..." onClick={() => void takePhoto()}>
                <span className="inline-flex items-center gap-2"><UserCheck className="h-4 w-4" aria-hidden="true" /> Take selfie</span>
              </Button>
            </div>
          </div>
        </div>
      )}

      {cameraStatus === "captured" && previewUrl && (
        <div className="flex flex-col gap-gutter-sm">
          <div className="mx-auto w-full max-w-md overflow-hidden rounded-md border border-outline-variant bg-surface-card aspect-[4/3]">
            <img src={previewUrl} alt="Captured selfie preview" className="h-full w-full object-cover" />
          </div>
          <div className="flex flex-wrap items-center gap-gutter-sm">
            <Button type="button" variant="secondary" className="w-auto" disabled={disabled || state.busy} onClick={handleRetake}>
              <RotateCcw className="h-4 w-4" aria-hidden="true" /> Retake selfie
            </Button>
            {state.busy && (
              <span role="status" className="flex items-center gap-1.5 text-body-sm text-on-surface-muted">
                <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" /> Uploading and scanning...
              </span>
            )}
            {state.done && !state.busy && (
              <span className="flex items-center gap-1 text-body-sm text-[#006A61]">
                <Check className="h-4 w-4" aria-hidden="true" /> Live selfie ready
              </span>
            )}
          </div>
        </div>
      )}

      {state.error && <p role="alert" className="text-body-sm text-error">{state.error}</p>}
    </div>
  );
}
