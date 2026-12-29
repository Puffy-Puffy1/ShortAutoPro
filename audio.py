#!/usr/bin/env python3
"""Piper TTS with profile speech direction and loudness-safe output."""
import json,math,os,shutil,subprocess,tempfile,wave
from datetime import date,datetime
from pathlib import Path
from typing import Any
from subprocess_guard import check_output_group, run_group
import edge_tts_adapter
from tts_engine_policy import select_tts_engine
from runtime_config import env_short_id
BASE=Path(os.getenv("SHORTAUTOPRO_BASE",os.path.expanduser("~/ShortAutoPro"))).resolve();SHORT_ID=env_short_id();R=BASE/"roteiros";ROTEIRO=R/f"short_{SHORT_ID}.txt";SPEECH=R/f"speech_{SHORT_ID}.txt";SPEECH_PLAN=R/f"speech_{SHORT_ID}.json";AUDIO_DIR=BASE/"audios";VOICE_DIR=BASE/"piper"/"voice";AUDIO_DIR.mkdir(parents=True,exist_ok=True);MP3=AUDIO_DIR/f"short_{SHORT_ID}.mp3";MODEL=os.getenv("PIPER_MODEL","pt_BR-faber-medium").strip() or "pt_BR-faber-medium";MODEL_PATH=Path(MODEL).expanduser();MODEL_FILE=MODEL_PATH if MODEL_PATH.is_absolute() and MODEL_PATH.is_file() else VOICE_DIR/f"{MODEL}.onnx";

def resolve_model_arg(model_name:str,model_file:Path,voice_dir:Path)->str:
 if not model_file.is_file():return str(model_name)
 try:
  if not Path(model_name).expanduser().is_absolute() and model_file.resolve().parent==voice_dir.resolve():
   return model_file.stem
 except OSError:pass
 return str(model_file)
MODEL_ARG=resolve_model_arg(MODEL,MODEL_FILE,VOICE_DIR);REPORT=BASE/"reports"/"evolution"/f"audio_{SHORT_ID}.json"
def bounded(name,default,low,high):
 try:v=float(os.getenv(name,str(default)))
 except Exception:v=float(default)
 if not math.isfinite(v):v=float(default)
 return max(low,min(high,v))
TARGET_LUFS=bounded("SAP_AUDIO_TARGET_LUFS",-14,-24,-10);TRUE_PEAK_DB=bounded("SAP_AUDIO_TRUE_PEAK_DB",-1.5,-3,-0.5);LRA=bounded("SAP_AUDIO_LRA",7,1,20)
def fail(msg):raise RuntimeError(msg)
def atomic_json(path:Path,payload:Any):
 path.parent.mkdir(parents=True,exist_ok=True);fd,t=tempfile.mkstemp(prefix=f".{path.name}.",suffix=".tmp",dir=str(path.parent))
 try:
  with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(payload,f,ensure_ascii=False,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
  os.replace(t,path)
 except Exception:
  try:os.unlink(t)
  except OSError:pass
  raise
def read_plan()->list[dict[str,Any]]:
 try:d=json.loads(SPEECH_PLAN.read_text(encoding="utf-8"));chunks=d.get("chunks",[]) if isinstance(d,dict) else [];return [x for x in chunks if isinstance(x,dict) and str(x.get("text","")).strip()]
 except Exception:return []
def piper_sample_rate()->int:
 try:
  config_path=MODEL_FILE.with_suffix(".onnx.json")
  config=json.loads(config_path.read_text(encoding="utf-8"))
  rate=int(config.get("audio",{}).get("sample_rate",22050))
  return max(8000,min(48000,rate))
 except Exception:return 22050
def convert_piper_output(source:Path,dest:Path,sample_rate:int)->None:
 """Accept both WAV output and the raw float32 output used by Termux Piper builds."""
 try:
  with source.open("rb") as handle:header=handle.read(4)
 except OSError as exc:fail(f"saída Piper ausente: {exc}")
 if header==b"RIFF":
  os.replace(source,dest)
 else:
  try:
   run_group([
    "ffmpeg","-y","-hide_banner","-loglevel","error",
    "-f","f32le","-ar",str(sample_rate),"-ac","1","-i",str(source),
    "-c:a","pcm_s16le","-ar",str(sample_rate),str(dest)
   ],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=120)
  except Exception as exc:fail(f"não foi possível converter áudio RAW do Piper: {exc}")
  finally:
   try:source.unlink(missing_ok=True)
   except OSError:pass
 if not dest.is_file() or dest.stat().st_size<=44:fail("Piper não produziu WAV válido")
 try:
  with wave.open(str(dest),"rb") as audio_file:
   if audio_file.getnframes()<=0 or audio_file.getframerate()<=0 or audio_file.getnchannels()<=0:fail("Piper produziu WAV sem frames válidos")
 except (wave.Error,EOFError,OSError) as exc:fail(f"Piper não produziu WAV PCM válido: {exc}")
def piper_wav(text:str,dest:Path,env:dict[str,str])->None:
 raw=dest.with_suffix(".piper.raw")
 try:
  run_group(["piper","-m",MODEL_ARG,"-f",str(raw),"--",text],env=env,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,timeout=180)
 except subprocess.TimeoutExpired:fail("Piper excedeu 180 segundos")
 except subprocess.CalledProcessError as exc:fail(f"Piper falhou ({exc.returncode}): {(exc.stderr or '')[-700:]}")
 if not raw.is_file() or raw.stat().st_size<=0:fail("Piper não produziu arquivo de áudio")
 convert_piper_output(raw,dest,piper_sample_rate())

def audio_duration(path:Path)->float:
 raw=check_output_group(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],text=True,stderr=subprocess.DEVNULL,timeout=30).strip();v=float(raw)
 if not math.isfinite(v) or v<5:fail(f"duração de áudio inválida: {v}")
 return v
def render_segmented(chunks:list[dict[str,Any]],work:Path,env:dict[str,str])->Path:
 wavs=[]
 for i,ch in enumerate(chunks,1):
  source_wav=work/f"chunk_{i:02d}_piper.wav";wav=work/f"chunk_{i:02d}.wav";piper_wav(str(ch.get("tts_text") or ch.get("text","")),source_wav,env);tempo=bounded_value(ch.get("tempo"),1.0,0.90,1.10);pause=max(0,min(700,int(ch.get("pause_ms",150) or 150)))/1000
  filt=f"atempo={tempo:.4f},aresample=44100,apad=pad_dur={pause:.3f}"
  run_group(["ffmpeg","-y","-loglevel","error","-i",str(source_wav),"-af",filt,"-ar","44100","-ac","1","-c:a","pcm_s16le",str(wav)],check=True,timeout=120);wavs.append(wav)
 concat=work/"chunks.txt";concat.write_text("".join("file '"+str(p).replace("'","'\\''")+"'\n" for p in wavs),encoding="utf-8");combined=work/"speech.wav";run_group(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",str(concat),"-c:a","pcm_s16le",str(combined)],check=True,timeout=120);return combined
def bounded_value(value,default,low,high):
 try:v=float(value)
 except Exception:v=float(default)
 if not math.isfinite(v):v=float(default)
 return max(low,min(high,v))
def render_single(text:str,work:Path,env:dict[str,str])->Path:
 source_wav=work/"speech_piper.wav";wav=work/"speech.wav";piper_wav(text,source_wav,env);run_group(["ffmpeg","-y","-loglevel","error","-i",str(source_wav),"-ar","44100","-ac","1","-c:a","pcm_s16le",str(wav)],check=True,timeout=120);return wav
def main()->int:
 engine=select_tts_engine(
  os.getenv("SAP_TTS_ENGINE","piper"),
  piper_executable_available=shutil.which("piper") is not None,
  piper_model_available=MODEL_FILE.is_file(),
  edge_executable_available=shutil.which("edge-tts") is not None,
 )
 if engine not in {"piper","edge","kokoro","recorded"}:
  print(f"ERRO: SAP_TTS_ENGINE inválido: {engine}");return 2
 source=SPEECH if SPEECH.is_file() else ROTEIRO
 if not source.is_file():print(f"ERRO: roteiro/speech não encontrado: {source}");return 1
 text=source.read_text(encoding="utf-8").strip()
 if not text or len(text)>20000:print("ERRO: texto TTS vazio ou excessivo");return 1
 if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
  print("ERRO: FFmpeg/ffprobe ausente");return 1
 if engine=="piper" and (shutil.which("piper") is None or not MODEL_FILE.is_file()):
  print(f"ERRO: Piper ou modelo de voz ausente: {MODEL_FILE}");return 1
 if engine=="edge" and shutil.which("edge-tts") is None:
  print("ERRO: edge-tts ausente; execute novamente termux_setup.sh");return 1
 recorded_path=Path(os.getenv("SAP_RECORDED_VOICE_PATH","")).expanduser() if engine=="recorded" else None
 if engine=="recorded" and (not recorded_path or not recorded_path.is_file()):
  print("ERRO: SAP_RECORDED_VOICE_PATH precisa apontar para sua gravação de voz.");return 1
 env=os.environ.copy();env["PIPER_VOICE_PATH"]=str(VOICE_DIR)
 chunks=read_plan();work=Path(tempfile.mkdtemp(prefix=f"sap_tts_{SHORT_ID}_",dir=str(AUDIO_DIR)))
 voice=(
  os.getenv("SAP_EDGE_TTS_VOICE","pt-BR-FranciscaNeural") if engine=="edge"
  else os.getenv("SAP_KOKORO_VOICE","pf_dora") if engine=="kokoro"
  else str(recorded_path) if engine=="recorded"
  else MODEL
 )
 print("\n================================\nGERANDO VOZ - SHORTAUTOPRO\nDYNAMIC SPEECH + LOUDNESS\n================================")
 print(f"Motor: {engine}\nVoz: {voice}\nChunks dirigidos: {len(chunks) if chunks else 0}\nMaster de voz: {TARGET_LUFS:.1f} LUFS | TP {TRUE_PEAK_DB:.1f} dB")
 try:
  if engine=="edge":
   wav=edge_tts_adapter.render(text,chunks,work,env)
  elif engine=="kokoro":
   import kokoro_tts_adapter
   wav=kokoro_tts_adapter.render(text,chunks,work,env)
  elif engine=="recorded":
   import recorded_voice_adapter
   wav=recorded_voice_adapter.render(recorded_path,work)
  else:
   wav=render_segmented(chunks,work,env) if chunks else render_single(text,work,env)
  tmp=work/"final.mp3";loud=f"loudnorm=I={TARGET_LUFS:.1f}:TP={TRUE_PEAK_DB:.1f}:LRA={LRA:.1f}"
  run_group(["ffmpeg","-y","-loglevel","error","-i",str(wav),"-af",loud,"-ar","44100","-ac","1","-codec:a","libmp3lame","-b:a","160k",str(tmp)],check=True,timeout=180)
  dur=audio_duration(tmp);os.replace(tmp,MP3)
 except Exception as exc:
  print(f"ERRO AUDIO: {exc}");return 1
 finally:
  shutil.rmtree(work,ignore_errors=True)
 report={"short_id":SHORT_ID,"generated_at":datetime.now().astimezone().isoformat(timespec="seconds"),"model":voice,"engine":engine,"speech_directed":source==SPEECH,"denoise":os.getenv("SAP_AUDIO_DENOISE","off") if engine=="recorded" else "not_applicable","dynamic_chunks":len(chunks),"duration_seconds":round(dur,3),"mastering":{"filter":"loudnorm","target_lufs":TARGET_LUFS,"true_peak_db":TRUE_PEAK_DB,"lra":LRA,"bitrate":"160k","sample_rate":44100,"channels":1},"status":"PASS"}
 try:atomic_json(REPORT,report)
 except Exception as exc:print(f"AVISO relatório: {exc}")
 print(f"\nÁUDIO {engine.upper()} GERADO | {dur:.2f}s\n{MP3}\n");return 0
if __name__=="__main__":raise SystemExit(main())
