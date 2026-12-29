# Visual Media Toolchain

Este guia descreve os recursos visuais e de áudio opcionais do ShortAutoPro. Os recursos leves integram o Render V2; processadores maiores só são executados quando você os ativa expressamente.

## 1. LUT cinematográfico .cube

O repositório inclui assets/luts/cinematic_soft.cube, um LUT 3D 9×9×9 pequeno, com ajuste discreto de contraste, sombras ligeiramente frias e realces quentes. FFmpeg aplica lut3d na saída de cada cena; no desktop o vídeo Remotion recebe o mesmo LUT após a composição.

    export SAP_COLOR_LUT="cinematic_soft"
    # Para desligar:
    export SAP_COLOR_LUT="none"

Outros LUTs .cube podem ficar em assets/luts/. O caminho aceita arquivos locais até 2 MB.

## 2. Montserrat e Poppins

    python tools/install_visual_assets.py --fonts
    export SAP_STUDIO_FONT="Montserrat"  # ou Poppins

O instalador guarda Montserrat variável, Poppins Regular/Bold e os arquivos SIL Open Font License. FFmpeg usa a família escolhida, tenta a alternativa e depois usa a fonte do sistema. O Remotion usa Montserrat, Poppins e Arial como fallback.

## 3. Lucide e Twemoji

O Remotion usa ícones Lucide importados individualmente para chamadas Vox. No Termux/FFmpeg, um rasterizador local gera pequenos PNGs Lucide-style sem Pillow ou dependências externas; o Render V2 congela esses ícones junto com os PNGs Twemoji e a timeline.

    python tools/install_visual_assets.py --twemoji --icons

O instalador guarda assets/twemoji/ATTRIBUTION.txt. Twemoji exige atribuição CC BY 4.0; Lucide usa licença ISC. Os ícones são chamadas gráficas leves, não um sistema completo de animação vetorial. O Render V2 também escreve manifests/SHORT_ID_asset_credits.txt com os créditos dos PNGs usados, para incluir na descrição ou nos créditos do vídeo.

## 4. Natural Earth

O Render V2 pode criar cartões de mapa nacional 480×250 a partir de Natural Earth 1:110m. O GeoJSON é baixado sob demanda e fica em cache em cache/natural-earth/; não são necessárias bibliotecas GIS nem chaves de API.

    export SAP_MAP_OVERLAYS="auto"  # padrão
    export SAP_MAP_OVERLAYS="0"     # desativar

O mapa só é tentado quando a cena contém um país ou cidade reconhecível. Sem correspondência ou sem rede, a cena original é mantida. Esta versão destaca fronteiras nacionais contemporâneas; não inventa limites de impérios antigos, rotas de batalha, linhas de frente ou territórios disputados.

## 5. Efeitos CC0 do Freesound

Nenhum áudio de terceiros é incluído sem licença confirmada. O Sound Design Engine propõe hit_soft, riser_hit, subtle_tick e resolve_soft. O mixer aplica os efeitos CC0 locais com volume baixo, fade curto e atraso sincronizado à cena, mantendo a voz em primeiro plano.

Baixe manualmente um efeito pela página individual do Freesound e confira se a licença daquele arquivo é CC0 ou CC0-1.0. Depois importe:

    python tools/import_cc0_sfx.py \
      --file "$HOME/storage/downloads/hit.wav" \
      --type hit_soft \
      --source-url "https://freesound.org/people/CREATOR/sounds/ID/" \
      --creator "Nome do criador" \
      --license CC0-1.0

O importador calcula SHA-256 e grava assets/sfx/manifest.json. O relatório de mixagem também registra autor, URL, licença e hash de cada efeito usado. Outros tipos de licença são rejeitados pelo mixer CC0-only. A API gratuita do Freesound tem restrições de uso comercial; por isso, o projeto não automatiza chamadas à API. Para um produto comercial, use apenas downloads cuja página individual confirme CC0 e conserve URL, autor e hash.

## 6. Kokoro TTS 82M (opcional)

O adapter usa a pipeline oficial em português brasileiro, lang_code="p", e limita os blocos de fala para reduzir o uso de memória.

    python tools/install_optional_processors.py --kokoro
    export SAP_TTS_ENGINE="kokoro"
    export SAP_KOKORO_VOICE="pf_dora"  # pf_dora | pm_alex | pm_santa
    export SAP_KOKORO_DEVICE="cpu"

O modelo tem 82M de parâmetros, mas a instalação do runtime, PyTorch, espeak-ng e o primeiro carregamento ainda podem ser pesados. A compatibilidade das wheels e o desempenho precisam ser verificados no próprio Termux. Piper continua sendo o padrão; Kokoro não é selecionado pelo modo auto.

## 7. rembg (opcional)

    python tools/install_optional_processors.py --rembg
    export SAP_REMBG="1"

O recorte usa U2NetP por padrão e só é tentado em cenas humanas/objetos elegíveis nos perfis Vox/Paper. O RGBA derivado é guardado separadamente do original e composto sobre fundo de papel. Se o modelo ou a memória falhar, o asset validado original continua no vídeo.

## 8. Real-ESRGAN (opcional)

A integração usa uma build externa realesrgan-ncnn-vulkan; o repositório não baixa binários nem pesos grandes automaticamente.

    python tools/install_optional_processors.py --realesrgan
    export SAP_REALESRGAN_BIN="$HOME/bin/realesrgan-ncnn-vulkan"
    export SAP_REALESRGAN="1"
    export SAP_REALESRGAN_SCALE="2"  # 2, 3 ou 4
    export SAP_REALESRGAN_TILE="256"

O 2× é o ponto inicial mais conservador para celular. A disponibilidade de uma build compatível com Android/Termux e Vulkan precisa ser verificada no aparelho. Sem binário configurado, o original é usado; upscale não recupera detalhes ausentes na fonte.

## 9. DeepFilterNet (apenas voz gravada)

DeepFilterNet não é aplicado à narração sintética. Ele só é executado quando você escolhe uma gravação própria:

    python tools/install_optional_processors.py --deepfilternet
    export SAP_TTS_ENGINE="recorded"
    export SAP_RECORDED_VOICE_PATH="$HOME/storage/shared/Music/narration.wav"
    export SAP_AUDIO_DENOISE="deepfilternet"

A instalação requer PyTorch e torchaudio CPU/CUDA compatíveis primeiro. O adaptador converte a gravação de entrada para WAV mono 48 kHz antes de chamar o comando deepFilter e só depois normaliza o resultado para o pipeline de voz. Para voltar ao Piper sem denoise:

    export SAP_TTS_ENGINE="piper"
    export SAP_AUDIO_DENOISE="off"

## Peso e comportamento padrão

| Recurso | Padrão | Peso operacional |
|---|---|---|
| LUT, fontes e Lucide/Twemoji | integrado/leve | baixo |
| Natural Earth | sob demanda e em cache | baixo a moderado no primeiro download |
| SFX CC0 | sem arquivos de terceiros até importação | baixo |
| Kokoro | desligado | alto na instalação/modelo |
| rembg | desligado | alto em CPU/modelo |
| Real-ESRGAN | desligado | alto; depende de binário/Vulkan |
| DeepFilterNet | desligado | alto; apenas voz gravada |

Os processadores pesados têm verificação de RAM e opt-in. Uma falha de processador opcional não deve substituir o original, interromper o render ou enfraquecer os gates de mídia, áudio, FFprobe e Release Gate. Assista a um MP4 completo no aparelho antes de habilitar esses processadores no uso diário.
