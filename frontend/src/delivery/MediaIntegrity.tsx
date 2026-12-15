import { useEffect, useRef, useState } from "react";
import { write, type Attempt } from "./deliveryApi";

type Detector = { detect(video: HTMLVideoElement): Promise<unknown[]> };
const faceDetector = () => (window as Window & {
  FaceDetector?: new (options: { maxDetectedFaces: number; fastMode: boolean }) => Detector;
}).FaceDetector;

export function hasFaceDetection() {
  return Boolean(faceDetector());
}

export default function MediaIntegrity({ attempt, csrf }: { attempt: Attempt; csrf: string }) {
  const { detect_faces: faces, detect_audio_activity: audio, snapshot_interval: interval } = attempt.integrity_policy ?? {};
  const videoRef = useRef<HTMLVideoElement>(null);
  const audioRef = useRef<AudioContext | null>(null);
  const [mediaWarning, setMediaWarning] = useState("");
  const [faceWarning, setFaceWarning] = useState("");
  const [audioWarning, setAudioWarning] = useState(false);
  const [audioPaused, setAudioPaused] = useState(false);

  useEffect(() => {
    if (!faces && !audio && !interval) return;
    let disposed = false;
    let stream: MediaStream | undefined;
    let timer: number | undefined;
    let analyser: AnalyserNode | undefined;
    let samples: Float32Array<ArrayBuffer> | undefined;
    let abnormalSince = 0;
    let loudSince = 0;
    let nextSnapshot = interval ? performance.now() + interval * 1000 : Infinity;
    const video = videoRef.current;
    const canvas = document.createElement("canvas");
    const DetectorClass = faceDetector();
    let detector: Detector | undefined;

    async function tick() {
      if (disposed) return;
      const now = performance.now();
      try {
        if (analyser && samples) {
          analyser.getFloatTimeDomainData(samples);
          const level = Math.sqrt(samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length);
          loudSince = level > 0.06 ? loudSince || now : 0;
          setAudioWarning(Boolean(loudSince && now - loudSince >= 3000));
        }
        if (video && video.readyState >= 2 && video.videoWidth && video.videoHeight) {
          if (detector) {
            try {
              const detected = await detector.detect(video);
              if (disposed) return;
              abnormalSince = detected.length !== 1 ? abnormalSince || now : 0;
              setFaceWarning(abnormalSince && now - abnormalSince >= 3000
                ? detected.length ? "More than one face is visible." : "Position your face within the camera view."
                : "");
            } catch {
              detector = undefined;
              if (!disposed) setFaceWarning("Face detection is unavailable on this device.");
            }
          }
          if (interval && now >= nextSnapshot && !document.hidden) {
            nextSnapshot = now + interval * 1000;
            const scale = Math.min(640 / video.videoWidth, 480 / video.videoHeight, 1);
            canvas.width = Math.max(1, Math.floor(video.videoWidth * scale));
            canvas.height = Math.max(1, Math.floor(video.videoHeight * scale));
            const context = canvas.getContext("2d");
            if (context) {
              context.drawImage(video, 0, 0, canvas.width, canvas.height);
              const snapshot = canvas.toDataURL("image/jpeg", 0.65).split(",")[1];
              await write<Attempt>(`attempts/${attempt.id}/`, csrf, { snapshot }, "PATCH");
              if (!disposed) setMediaWarning("");
            }
          }
        }
      } catch {
        if (!disposed) setMediaWarning("A camera snapshot could not be saved.");
      } finally {
        if (!disposed) timer = window.setTimeout(tick, 750);
      }
    }

    async function start() {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: Boolean(faces || interval), audio: Boolean(audio) });
        if (disposed) {
          stream.getTracks().forEach(track => track.stop());
          return;
        }
        stream.getTracks().forEach(track => track.addEventListener("ended", () => {
          if (!disposed) setMediaWarning("A monitoring device was disconnected.");
        }));
        if (video) {
          video.srcObject = stream;
          await video.play();
          if (disposed) return;
        }
        if (faces) {
          try {
            if (DetectorClass) detector = new DetectorClass({ maxDetectedFaces: 2, fastMode: true });
          } catch { detector = undefined; }
          if (!detector) setFaceWarning("Face detection is unavailable on this device.");
        }
        if (audio) {
          const context = new AudioContext();
          audioRef.current = context;
          analyser = context.createAnalyser();
          samples = new Float32Array(analyser.fftSize);
          context.createMediaStreamSource(stream).connect(analyser);
          setAudioPaused(context.state !== "running");
        }
        void tick();
      } catch {
        stream?.getTracks().forEach(track => track.stop());
        if (!disposed) setMediaWarning("Monitoring could not access the configured devices.");
      }
    }
    void start();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      stream?.getTracks().forEach(track => track.stop());
      if (video) video.srcObject = null;
      if (audioRef.current) void audioRef.current.close().catch(() => {});
      audioRef.current = null;
    };
  }, [attempt.id, csrf, faces, audio, interval]);

  if (!faces && !audio && !interval) return null;
  return <section aria-label="Exam device monitoring">
    {(faces || interval) && <video ref={videoRef} muted playsInline width={160} aria-label="Camera preview" />}
    {mediaWarning && <p role="status">{mediaWarning}</p>}
    {faceWarning && <p role="status">{faceWarning}</p>}
    {audioWarning && <p role="status">Sustained sound detected near the microphone.</p>}
    {audioPaused && <button type="button" className="secondary-button" onClick={() => {
      void audioRef.current?.resume().then(() => setAudioPaused(false)).catch(() => {
        setMediaWarning("The browser could not activate microphone monitoring.");
      });
    }}>Activate microphone monitoring</button>}
  </section>;
}
