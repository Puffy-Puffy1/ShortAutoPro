import React from "react";
import { ArrowRight, Lightbulb, MapPin, Search, Zap } from "lucide-react";
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type TimelineScene = {
  scene_id: string;
  start_time: number;
  end_time: number;
  duration: number;
  asset: string;
  asset_type: "image" | "video";
  transition?: {type?: string; duration?: number};
  effect?: {zoom_start?: number; zoom_end?: number; pan?: string; pan_start?: number; pan_end?: number};
  overlay?: {eyebrow?: string; headline?: string; callout?: {icon?: string; label?: string; twemoji_code?: string}; emoji_asset?: string};
  map_asset?: string;
  map_label?: string;
  map_source?: string;
  map_attribution?: string;
  cutout?: boolean;
};

export type SubtitleCue = {
  start: number;
  end: number;
  text: string;
};

export type RenderProps = {
  width?: number;
  height?: number;
  fps?: number;
  duration_target?: number;
  timeline?: {scenes: TimelineScene[]; subtitles?: SubtitleCue[]; creative_style?: string; transition?: string; transition_duration?: number; duration?: number};
};

const fit: React.CSSProperties = {
  width: "100%",
  height: "100%",
  objectFit: "cover",
};

const Scene: React.FC<{scene: TimelineScene; creativeStyle: string; sceneIndex: number; transitionFrames: number}> = ({scene, creativeStyle, sceneIndex, transitionFrames}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  // A component inside Sequence receives a frame relative to that sequence.
  // Sequence.from already applies the scene's global start_time.
  const local = Math.max(0, frame);
  const frames = Math.max(1, Math.round(scene.duration * fps));
  const progress = Math.min(1, local / Math.max(1, frames - 1));
  const z1 = Number(scene.effect?.zoom_start ?? 1);
  const z2 = Number(scene.effect?.zoom_end ?? z1);
  const zoom = interpolate(progress, [0, 1], [z1, z2], {extrapolateLeft: "clamp", extrapolateRight: "clamp"});
  const pan = String(scene.effect?.pan || "center").toLowerCase();
  const panStart = Number(scene.effect?.pan_start ?? (pan === "left" ? 0.72 : pan === "right" ? 0.12 : 0.42));
  const panEnd = Number(scene.effect?.pan_end ?? (pan === "left" ? 0.12 : pan === "right" ? 0.72 : panStart));
  const cameraX = interpolate(progress, [0, 1], [panStart, panEnd], {extrapolateLeft: "clamp", extrapolateRight: "clamp"});
  const x = (0.5 - cameraX) * 12;
  const y = 0;
  const transitionProgress = transitionFrames > 0 ? Math.min(1, Math.max(0, local / transitionFrames)) : 1;
  const opacity = sceneIndex > 0 && (creativeStyle === "one_take" || creativeStyle === "paper")
    ? transitionProgress
    : 1;
  const paperWipe = creativeStyle === "paper" && sceneIndex > 0 && transitionFrames > 0
    ? "inset(0 " + ((1 - transitionProgress) * 100) + "% 0 0)"
    : "inset(0 0 0 0)";
  const bannerBackground = creativeStyle === "vox_explainer" ? "rgba(7,27,51,0.93)"
    : creativeStyle === "paper" ? "rgba(233,216,188,0.97)"
    : creativeStyle === "one_take" ? "rgba(7,17,30,0.56)" : "transparent";
  const bannerColor = creativeStyle === "paper" ? "#3B2B1D" : "#FFFFFF";
  const eyebrowColor = creativeStyle === "vox_explainer" ? "#F5C542"
    : creativeStyle === "paper" ? "#A74D2E" : "#B9D9EA";

  const src = staticFile(scene.asset);
  const iconName = String(scene.overlay?.callout?.icon || "");
  const CalloutIcon = iconName === "map-pin" ? MapPin
    : iconName === "search" ? Search
    : iconName === "lightbulb" ? Lightbulb
    : iconName === "zap" ? Zap : ArrowRight;
  const calloutPulse = 1 + Math.sin((frame / Math.max(1, fps)) * Math.PI * 2.4) * 0.055;
  return (
    <AbsoluteFill style={{opacity, clipPath: paperWipe, transform: `scale(${zoom}) translate(${x}%, ${y}%)`}}>
      {scene.cutout && <AbsoluteFill style={{backgroundColor: creativeStyle === "paper" ? "#E9D8BC" : "#071B33"}} />}
      {scene.asset_type === "video" ? (
        <OffthreadVideo src={src} muted style={fit} />
      ) : (
        <Img
          src={src}
          style={scene.cutout
            ? {width: "72%", height: "70%", objectFit: "contain", position: "absolute", left: "14%", top: "15%"}
            : fit}
        />
      )}
      {scene.map_asset && (
        <div style={{
          position: "absolute", right: "3.5%", bottom: "17%",
          width: "31%", maxWidth: 360, minWidth: 190,
          padding: 8, borderRadius: 12,
          background: "rgba(7,18,32,0.91)",
          border: "1px solid rgba(244,205,126,0.65)",
          boxShadow: "0 8px 24px rgba(0,0,0,0.28)",
          pointerEvents: "none",
        }}>
          <Img src={staticFile(scene.map_asset)} style={{width: "100%", height: "auto", display: "block", borderRadius: 7}} />
          {scene.map_label && (
            <div style={{fontFamily: "Montserrat, Poppins, Arial, sans-serif", color: "#F4D08A", fontSize: Math.max(14, Math.round(width * 0.016)), fontWeight: 800, padding: "5px 3px 1px"}}>
              {scene.map_label}
            </div>
          )}
          <div style={{fontFamily: "Montserrat, Poppins, Arial, sans-serif", fontSize: 9, opacity: 0.58, color: "white", padding: "1px 3px 0"}}>
            {scene.map_attribution || "Natural Earth"}
          </div>
        </div>
      )}
      {scene.overlay?.callout && (
        <div style={{
          position: "absolute", top: "20%", right: "5.5%",
          display: "flex", alignItems: "center", gap: 10,
          padding: "9px 13px", borderRadius: 12,
          color: "#F9D36B", background: "rgba(7,27,51,0.92)",
          border: "1px solid rgba(245,197,66,0.62)",
          boxShadow: "0 5px 18px rgba(0,0,0,0.24)",
          fontFamily: "Montserrat, Poppins, Arial, sans-serif",
          fontSize: Math.max(13, Math.round(width * 0.015)),
          fontWeight: 900, letterSpacing: 1.2,
          transform: `scale(${calloutPulse})`,
          pointerEvents: "none",
        }}>
          <CalloutIcon size={Math.max(18, Math.round(width * 0.024))} strokeWidth={2.6} />
          {scene.overlay.emoji_asset && (
            <Img src={staticFile(scene.overlay.emoji_asset)} style={{width: Math.max(22, Math.round(width * 0.03)), height: Math.max(22, Math.round(width * 0.03)), objectFit: "contain"}} />
          )}
          <span>{scene.overlay.callout.label}</span>
        </div>
      )}
      {scene.overlay?.headline && creativeStyle !== "documentary" && (
        <div style={{
          position: "absolute", top: "6%", left: "5.5%", right: "5.5%",
          padding: "2.5% 3.2%", background: bannerBackground,
          borderLeft: creativeStyle === "vox_explainer" ? "10px solid #F5C542"
            : creativeStyle === "paper" ? "8px solid #D96A3B" : "0",
          boxShadow: creativeStyle === "paper" ? "5px 7px 0 rgba(44,30,18,0.18)" : "0 4px 18px rgba(0,0,0,0.18)",
          transform: creativeStyle === "paper" ? "rotate(-0.7deg)" : "none",
          color: bannerColor, textAlign: "left", pointerEvents: "none",
        }}>
          <div style={{fontSize: Math.max(16, Math.round(width * 0.018)), fontWeight: 800, color: eyebrowColor, letterSpacing: 2, marginBottom: 7}}>
            {scene.overlay.eyebrow || ("CENA " + (sceneIndex + 1))}
          </div>
          <div style={{fontSize: Math.max(26, Math.round(width * 0.037)), fontWeight: 900, lineHeight: 1.08, overflowWrap: "anywhere"}}>
            {scene.overlay.headline}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};

const Subtitles: React.FC<{cues: SubtitleCue[]}> = ({cues}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const time = frame / fps;
  const active = cues.filter((cue) => time >= cue.start && time < cue.end);
  if (!active.length) return null;
  return (
    <AbsoluteFill style={{justifyContent: "flex-end", alignItems: "center", padding: "0 70px 210px", pointerEvents: "none"}}>
      <div style={{
        maxWidth: "92%",
        padding: "14px 22px",
        borderRadius: 16,
        background: "rgba(0,0,0,0.55)",
        color: "white",
        fontFamily: "Montserrat, Poppins, Arial, sans-serif",
        fontSize: 58,
        fontWeight: 800,
        lineHeight: 1.12,
        textAlign: "center",
        textShadow: "0 3px 8px rgba(0,0,0,0.8)",
      }}>
        {active[active.length - 1].text}
      </div>
    </AbsoluteFill>
  );
};

export const RenderComposition: React.FC<RenderProps> = ({timeline}) => {
  const {fps} = useVideoConfig();
  const creativeStyle = String(timeline?.creative_style || "documentary");
  const transitionFrames = Math.max(0, Math.round(Number(timeline?.transition_duration || 0) * fps));
  return (
    <AbsoluteFill style={{backgroundColor: "#000", overflow: "hidden"}}>
      {(timeline?.scenes || []).map((scene, index) => {
        const overlap = transitionFrames;
        const extend = overlap > 0 && (index === 0 || index >= 2) ? overlap : 0;
        const rewind = overlap > 0 && index >= 2 ? overlap : 0;
        return (
          <Sequence
            key={scene.scene_id}
            from={Math.max(0, Math.round(scene.start_time * fps) - rewind)}
            durationInFrames={Math.max(1, Math.round(scene.duration * fps) + extend)}
          >
            <Scene scene={scene} creativeStyle={creativeStyle} sceneIndex={index} transitionFrames={overlap} />
          </Sequence>
        );
      })}
      <Subtitles cues={timeline?.subtitles || []} />
    </AbsoluteFill>
  );
};
