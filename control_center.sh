#!/data/data/com.termux/files/usr/bin/bash
set -u
set -o pipefail
BASE="${SHORTAUTOPRO_BASE:-$HOME/ShortAutoPro}"
MAIN="$BASE/main.py"
BRAIN="$BASE/shortauto_brain.py"
DIRECTOR_AI="$BASE/shortauto_director_ai.py"
ASSET_LIBRARY="$BASE/shortauto_asset_library.py"
REPAIR_ENGINE="$BASE/shortauto_repair_engine.py"
INTELLIGENCE="$BASE/shortauto_intelligence_layer.py"
PRODUCTION_CENTER="$BASE/production_center.py"
RESET="\033[0m";BOLD="\033[1m";GREEN="\033[32m";YELLOW="\033[33m";RED="\033[31m";CYAN="\033[36m"
pausa(){ echo; read -r -p "Pressione Enter para voltar..." _ || true; }
cabecalho(){ clear 2>/dev/null || printf '\033c'; echo -e "${BOLD}${CYAN}"; echo "======================================"; echo " SHORTAUTO PRO - CONTROL CENTER 4.0"; echo "   CANONICAL + SHORTAUTO BRAIN"; echo "======================================"; echo -e "${RESET}"; }
rodar_shell(){ local arquivo="$1";shift;[ -f "$BASE/$arquivo" ]||{ echo "ERRO: $arquivo não encontrado.";return 1;};bash "$BASE/$arquivo" "$@"; }
rodar_main(){ [ -f "$MAIN" ]||{ echo "ERRO: main.py não encontrado.";return 1;};python "$MAIN" "$@"; }
rodar_brain(){ [ -f "$BRAIN" ]||{ echo "ERRO: shortauto_brain.py não encontrado.";return 1;};python "$BRAIN" "$@"; }
rodar_director(){ [ -f "$DIRECTOR_AI" ]||{ echo "ERRO: shortauto_director_ai.py não encontrado.";return 1;};python "$DIRECTOR_AI" "$@"; }
rodar_assets(){ [ -f "$ASSET_LIBRARY" ]||{ echo "ERRO: shortauto_asset_library.py não encontrado.";return 1;};python "$ASSET_LIBRARY" "$@"; }
rodar_repair(){ [ -f "$REPAIR_ENGINE" ]||{ echo "ERRO: shortauto_repair_engine.py não encontrado.";return 1;};python "$REPAIR_ENGINE" "$@"; }
rodar_intelligence(){ [ -f "$INTELLIGENCE" ]||{ echo "ERRO: shortauto_intelligence_layer.py não encontrado.";return 1;};python "$INTELLIGENCE" "$@"; }
rodar_production_center(){ [ -f "$PRODUCTION_CENTER" ]||{ echo "ERRO: production_center.py não encontrado.";return 1;};python "$PRODUCTION_CENTER" "$@"; }
ultimo_video(){ local video;video="$(find "$BASE/videos" -maxdepth 1 -type f -name 'short_v6_*.mp4' -print0 2>/dev/null|xargs -0 -r ls -1t 2>/dev/null|head -1)";[ -n "$video" ]||{ echo "Nenhum vídeo V6 encontrado.";return;};echo "Último vídeo: $video";ffprobe -v error -show_entries format=duration,size -show_entries stream=codec_type,codec_name,width,height,avg_frame_rate -of default=noprint_wrappers=1 "$video" 2>/dev/null||true; }
mostrar_publish(){ local pack;pack="$(find "$BASE/roteiros" -maxdepth 1 -type f -name 'publish_*.txt' -print0 2>/dev/null|xargs -0 -r ls -1t 2>/dev/null|head -1)";[ -n "$pack" ]&&cat "$pack"||echo "Nenhum Publish Pack."; }
ver_manifests(){ find "$BASE/manifests" -maxdepth 1 -type f -name '*_release.json' -print0 2>/dev/null|xargs -0 -r ls -1t 2>/dev/null|head -10|while read -r arq;do python - "$arq" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
try:d=json.loads(p.read_text(encoding="utf-8"));print(f"{d.get('short_id','?')} | {d.get('decision','?')} | Score={d.get('shortautopro_score','?')}")
except Exception:print(f"{p.name} | JSON INVÁLIDO")
PY
done; }
storage_guard(){ echo "Simulação/status:";rodar_main storage status||return 1;echo;local r;read -r -p "Executar limpeza segura? [s/N]: " r||return 0;case "$r" in s|S|sim|SIM|Sim) rodar_main storage cleanup --execute;;*)echo "Cancelado.";;esac; }
visual_assets_menu(){
 echo "Recursos visuais leves:"
 echo "1) Instalar Montserrat, Poppins, Lucide e Twemoji"
 echo "2) Instalar Kokoro TTS (modelo de voz opcional)"
 echo "3) Instalar rembg CPU"
 echo "4) Instalar DeepFilterNet (requer PyTorch)"
 echo "5) Mostrar configuração Real-ESRGAN"
 echo "6) Importar efeito CC0 do Freesound"
 read -r -p "Escolha [1-6]: " visual_choice || return 1
 case "$visual_choice" in
  1) SHORTAUTOPRO_BASE="$BASE" python "$BASE/tools/install_visual_assets.py" --all;;
  2) SHORTAUTOPRO_BASE="$BASE" python "$BASE/tools/install_optional_processors.py" --kokoro;;
  3) SHORTAUTOPRO_BASE="$BASE" python "$BASE/tools/install_optional_processors.py" --rembg;;
  4) SHORTAUTOPRO_BASE="$BASE" python "$BASE/tools/install_optional_processors.py" --deepfilternet;;
  5) echo "Instale uma build compatível realesrgan-ncnn-vulkan e configure SAP_REALESRGAN_BIN no config.sh.";;
  6)
   local sfx_file sfx_type sfx_url sfx_creator sfx_license
   read -r -p "Caminho do áudio baixado: " sfx_file || return 1
   read -r -p "Tipo [hit_soft/riser_hit/subtle_tick/resolve_soft]: " sfx_type || return 1
   read -r -p "URL HTTPS da página Freesound: " sfx_url || return 1
   read -r -p "Nome do criador: " sfx_creator || return 1
   read -r -p "Licença [CC0-1.0]: " sfx_license || return 1
   sfx_license="${sfx_license:-CC0-1.0}"
   SHORTAUTOPRO_BASE="$BASE" python "$BASE/tools/import_cc0_sfx.py" \
    --file "$sfx_file" --type "$sfx_type" --source-url "$sfx_url" \
    --creator "$sfx_creator" --license "$sfx_license"
   ;;
  *) echo "Escolha inválida."; return 1;;
 esac
}

studio_generate(){
 local format_choice duration_choice tema style format
 echo "Formato de vídeo:"
 echo "1) Short vertical"
 echo "2) Vídeo longo horizontal"
 read -r -p "Escolha [1/2]: " format_choice || return 1
 case "$format_choice" in
  1) format="short"; echo "Duração: 30, 45 ou 60 segundos"; read -r -p "Duração [45]: " duration_choice; duration_choice="${duration_choice:-45}";;
  2) format="long"; echo "Duração: 10, 15 ou 20 minutos"; read -r -p "Duração [10]: " duration_choice; duration_choice="${duration_choice:-10}";;
  *) echo "Formato inválido."; return 1;;
 esac
 read -r -p "Tema (ex.: história, ciência, natureza, tecnologia, games): " tema || return 1
 read -r -p "Estilo [auto/documentary/cinematic/storytelling/animation/anime/cartoon/educational/horror/mystery/historical/nature/technology/vox_explainer/paper/one_take] (auto): " style || return 1
 style="${style:-auto}"
 local args=(studio --format "$format" --duration "$duration_choice" --style "$style")
 if [ -n "$tema" ]; then args+=(--theme "$tema"); fi
 echo
 echo "Modo gratuito: IA em nuvem desativada; o pipeline usará pesquisa e voz locais."
 rodar_main "${args[@]}"
}

status_sistema(){ echo "ARMAZENAMENTO:";df -h "$HOME"|tail -1||true;echo;du -sh "$BASE" 2>/dev/null||true;echo;echo "VÍDEOS:";find "$BASE/videos" -maxdepth 1 -type f -name 'short_v6_*.mp4' 2>/dev/null|wc -l;echo;echo "GIT:";git -C "$BASE" status --short||true; }
brain_status(){ local sid;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_brain status --short-id "$sid"; }
brain_prepare(){ local sid;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_brain prepare --short-id "$sid"; }
brain_quality(){ local sid;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_brain quality --short-id "$sid"; }
brain_record(){ local sid hook views avd pct likes comments subs;read -r -p "SHORT_ID: " sid;read -r -p "Hook variant [A/B/C/unknown]: " hook;read -r -p "Views: " views;read -r -p "Avg view duration (s): " avd;read -r -p "Percent viewed: " pct;read -r -p "Likes: " likes;read -r -p "Comments: " comments;read -r -p "Subscribers: " subs;rodar_brain record --short-id "$sid" --hook-variant "${hook:-unknown}" --views "${views:-0}" --avg-view-duration "${avd:-0}" --percent-viewed "${pct:-0}" --likes "${likes:-0}" --comments "${comments:-0}" --subscribers "${subs:-0}"; }
director_plan(){ local sid;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_director --short-id "$sid"; }
asset_status(){ rodar_assets status; }
repair_plan(){ local sid r;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_repair --short-id "$sid";echo;read -r -p "Executar 1 ciclo seguro de reparo? [s/N]: " r;case "$r" in s|S|sim|SIM|Sim) rodar_repair --short-id "$sid" --execute --max-cycles 1;;*) echo "Somente plano exibido.";;esac; }
intelligence_phase(){ local phase="$1" sid;read -r -p "SHORT_ID: " sid;[ -n "$sid" ]||{ echo "SHORT_ID vazio.";return 1;};rodar_intelligence "$phase" --short-id "$sid"; }
while true;do
 cabecalho
 echo "1) Gerar 1 Short (main.py)";echo "2) Gerar lote";echo "3) Retomar lote";echo "4) Status do lote";echo "5) Retomar Short";echo "6) Status da retomada";echo "7) Últimas releases";echo "8) Último Publish Pack";echo "9) Último vídeo";echo "10) Auditoria do repositório";echo "11) Storage Manager";echo "12) Status do sistema";echo "13) Preflight";echo "14) Health Check";echo "15) Diagnóstico";echo "16) Evolution Center";echo "17) Git status";echo "18) Últimos commits";echo "19) Brain - preparar Evidence/Story/A-B";echo "20) Brain - Quality Budget";echo "21) Brain - Status completo";echo "22) Brain - Registrar analytics";echo "23) Director AI - Provenance/Visual Intent";echo "24) Asset Library - Status";echo "25) Repair Engine - Plano/Executar";echo "26) Intelligence - PRE (Story/Claim Lock)";echo "27) Intelligence - SCENE (Entity/Time/Geo/Visual)";echo "28) Intelligence - MEDIA (Source/Cache/Aging)";echo "29) Intelligence - FINAL (Explainable QA/Confidence)";echo "30) Intelligence - Status completo";echo "31) Production Center - Status";echo "32) Production Doctor";echo "33) Production Profiler";echo "34) Production Watch";echo "35) Studio - Criar Short ou vídeo longo";echo "36) Visual assets e processadores opcionais";echo "0) Sair";echo
 read -r -p "Escolha: " OP||exit 0
 case "$OP" in
  1)cabecalho;unset SHORT_ID;rodar_main run||true;pausa;;
  2)cabecalho;read -r -p "Quantos Shorts? [1-10]: " q;if [[ "$q" =~ ^[0-9]+$ ]]&&[ "$q" -ge 1 ]&&[ "$q" -le 10 ];then rodar_shell batch_recovery.sh "$q"||true;else echo "Quantidade inválida.";fi;pausa;;
  3)cabecalho;rodar_shell batch_recovery.sh --resume||true;pausa;;
  4)cabecalho;rodar_shell batch_recovery.sh --status||true;pausa;;
  5)cabecalho;read -r -p "SHORT_ID para retomar: " sid;if [ -n "$sid" ];then rodar_main resume --short-id "$sid"||true;else echo "SHORT_ID obrigatório.";fi;pausa;;
  6)cabecalho;rodar_main resume --status||true;pausa;;
  7)cabecalho;ver_manifests;pausa;;
  8)cabecalho;mostrar_publish;pausa;;
  9)cabecalho;ultimo_video;pausa;;
  10)cabecalho;rodar_main audit||true;pausa;;
  11)cabecalho;storage_guard||true;pausa;;
  12)cabecalho;status_sistema;pausa;;
  13)cabecalho;rodar_shell preflight_check.sh||true;pausa;;
  14)cabecalho;rodar_shell health_check.sh||true;pausa;;
  15)cabecalho;rodar_shell diagnostico.sh||true;pausa;;
  16)cabecalho;rodar_shell evolution_center.sh||true;;
  17)cabecalho;git -C "$BASE" status;pausa;;
  18)cabecalho;git -C "$BASE" --no-pager log --oneline --decorate -10||true;pausa;;
  19)cabecalho;brain_prepare||true;pausa;;
  20)cabecalho;brain_quality||true;pausa;;
  21)cabecalho;brain_status||true;pausa;;
  22)cabecalho;brain_record||true;pausa;;
  23)cabecalho;director_plan||true;pausa;;
  24)cabecalho;asset_status||true;pausa;;
  25)cabecalho;repair_plan||true;pausa;;
  26)cabecalho;intelligence_phase pre||true;pausa;;
  27)cabecalho;intelligence_phase scene||true;pausa;;
  28)cabecalho;intelligence_phase media||true;pausa;;
  29)cabecalho;intelligence_phase final||true;pausa;;
  30)cabecalho;intelligence_phase status||true;pausa;;
  31)cabecalho;rodar_production_center status||true;pausa;;
  32)cabecalho;rodar_production_center doctor||true;pausa;;
  33)cabecalho;rodar_production_center profile||true;pausa;;
  34)cabecalho;rodar_production_center watch||true;pausa;;
  35)cabecalho;studio_generate||true;pausa;;
  36)cabecalho;visual_assets_menu||true;pausa;;
  0)clear 2>/dev/null||true;exit 0;;
  *)echo "Opção inválida.";sleep 1;;
 esac
done
