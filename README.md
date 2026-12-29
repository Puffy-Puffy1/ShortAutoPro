# ShortAutoPro

Automação de produção e montagem de vídeos para revisão e publicação manual. O projeto mantém um **pipeline canônico** para Shorts e oferece ferramentas complementares para vídeos longos e integração opcional com clipes gerados localmente.

O ShortAutoPro não publica automaticamente em redes sociais e não inclui, por padrão, um modelo de geração de vídeo. Ele prepara, renderiza, valida e exporta arquivos MP4.

## Recursos principais

- **Shorts verticais:** perfis de 30, 45 ou 60 segundos, em 1080 × 1920.
- **Studio para vídeos longos:** perfis de 10, 15 ou 20 minutos, em 1280 × 720.
- **Pipeline de produção:** tema ou assunto, roteiro, cenas, aquisição de mídia, áudio, legendas, edição, renderização, QA e pacote de publicação.
- **Retomada e rastreabilidade:** IDs por produção, checkpoints, manifests, verificações de integridade e gates de qualidade.
- **Clipes gerados localmente (opt-in):** worker com fila persistente, FFprobe e manifesto verificável. É necessário instalar e configurar um gerador compatível no aparelho; ele não vem embutido no repositório.
- **Long-form CLI separado:** runtime por capítulos, retomável, com fonte factual e créditos de mídia.

## Começar no Termux

O fluxo principal é direcionado ao Termux em Android ARM64. Faça o clone da branch consolidada `main`:

```bash
pkg update -y
pkg install -y git
git clone https://github.com/Puffy-Puffy1/ShortAutoPro.git
cd ShortAutoPro
git switch main
git pull --ff-only origin main
bash termux_setup.sh
```

O instalador prepara Python, FFmpeg/FFprobe, Whisper.cpp e a voz pt-BR. Na primeira execução, cria `config.sh` a partir do modelo sem segredos `config.example.sh`, sem sobrescrever uma configuração existente. Guarde chaves de API somente nesse arquivo local, que é ignorado pelo Git. O executável Piper para Termux é distribuído separadamente por terceiros e precisa ser revisado e instalado manualmente; o instalador informa essa etapa. Consulte [o guia completo do Studio](docs/TERMUX_STUDIO.md) antes da primeira produção.

## Comandos do Studio

Short vertical de 45 segundos:

```bash
python main.py studio --format short --duration 45 --theme "história" --style cinematic
```

Vídeo horizontal de 10 minutos:

```bash
python main.py studio --format long --duration 10 --theme "ciência" --style documentary
```

Para usar a chave Gemini configurada no ambiente, acrescente `--cloud-ai`. Por padrão, o Studio desativa essa chave e usa o modo gratuito/local disponível. Pesquisa e aquisição de mídia ainda podem depender de internet e de fontes públicas ou provedores configurados.

O painel interativo pode ser aberto com:

```bash
bash control_center.sh
```

## Diagnóstico de desempenho da renderização

Depois de uma produção concluída, consulte o perfil da renderização para comparar
o tempo de cada etapa e, quando disponível, o uso de CPU e o pico de memória RAM:

```bash
python production_profiler.py --short-id SEU_SHORT_ID --resources
```

O relatório mostra duração total e média por etapa, tempo de CPU (usuário +
sistema), pico de RSS e quantidade de execuções. Nas renderizações FFmpeg, as
etapas instrumentadas incluem codificação de cenas (`scene_encode`),
concatenação (`concat`) e gravação das legendas (`subtitle_burnin`).

Para agregar todas as execuções registradas para o mesmo ID:

```bash
python production_profiler.py --short-id SEU_SHORT_ID --history --resources
```

Os perfis ficam em `reports/performance/` dentro da pasta-base do projeto.
As métricas de CPU/RAM são coletadas apenas nas etapas instrumentadas e quando
o ambiente oferece Linux com `/proc`; em ambientes sem essa interface, a
duração continua disponível, mas CPU e pico de RAM aparecem como `--`.
Como a coleta é amostral, processos extremamente curtos podem não ser observados.
Os perfis criados antes da inclusão dessa telemetria não recebem CPU/RAM
retroativamente: gere uma nova produção para obter esses campos.

## Ferramentas de áudio e renderização

O pipeline canônico já utiliza **FFmpeg/FFprobe** para edição, codificação e validação e **Whisper.cpp** para transcrição local. O áudio usa Piper local por padrão e aceita **Edge TTS** opcional para vozes neurais online (`SAP_TTS_ENGINE=edge`, voz padrão `pt-BR-FranciscaNeural`). Edge TTS requer internet; Piper continua disponível para produção offline.

O Render V2 mantém Remotion (desktop) e FFmpeg (Android/Termux) como backends suportados. HyperFrames 0.10.59 está isolado como protótipo experimental, sem seleção pelo Render V2, até validar o formato real de projeto/timeline, CLI, sincronização e saída em um runner desktop. Não configure `SAP_RENDER_V2_BACKEND=hyperframes` nesta versão. Em todos os backends suportados, áudio, validação FFprobe e gates de release continuam no pipeline canônico.

## Visual Media Toolchain

LUTs .cube, Montserrat/Poppins, Lucide/Twemoji, mapas Natural Earth, efeitos CC0 e processadores opcionais de TTS/recorte/upscale/denoise estão documentados em [Visual Media Toolchain](docs/VISUAL_MEDIA_TOOLCHAIN.md). Os processadores pesados ficam desligados até opt-in explícito.

## Novos formatos criativos do Studio

O Studio inclui três perfis curtos nativos: **Vox Explainer** (explicação editorial com títulos e evidências), **Paper** (painéis com aparência de papel recortado e diorama) e **One Take** (movimento de câmera contínuo com transições sobrepostas). Eles usam o mesmo pipeline canônico, assets validados, áudio, legendas, renderizadores Remotion/FFmpeg e gates de QA; não criam um segundo gerador de vídeo.

Exemplos:

```bash
python main.py studio --format short --duration 45 --theme "como funciona a energia solar" --style vox_explainer
python main.py studio --format short --duration 30 --theme "como funciona uma usina" --style paper
python main.py studio --format short --duration 45 --theme "apresentação de produto" --style one_take
```

Paper usa a mesma faixa do Studio: 30, 45 ou 60 segundos. Os três estilos são apenas para Shorts; vídeos longos continuam usando os estilos tradicionais. One Take é uma implementação original do ShortAutoPro com movimento progressivo e dissolvências; ela não incorpora o código do projeto onetake, cuja licença PolyForm Noncommercial 1.0.0 não permite uso comercial. O perfil Paper também é uma implementação própria, sem reutilizar personagens, imagens ou arquivos de skills de terceiros.

Detalhes da implementação, compatibilidade e limites: [Perfis criativos do Studio](docs/CREATIVE_STYLES.md).

## Long-form CLI e geração local opcional

O comando `python main.py longform` é um runtime separado do Studio. A versão atual exige `GEMINI_API_KEY`, Piper, FFmpeg e FFprobe, além de acesso à internet para verificação de assunto e fontes. Portanto, **não é um fluxo totalmente offline nem o mesmo modo gratuito padrão do Studio**.

A integração com geração de vídeo local também é opcional. O arquivo `generative_video_poc/local_video_backend.example.json` é apenas um modelo de configuração: você precisa ter um gerador compatível e seus pesos instalados. O worker entrega clipes validados e um manifesto; isso, sozinho, ainda não é um vídeo final. Leia [a documentação da POC](generative_video_poc/README.md) e [a documentação da consolidação](docs/CONSOLIDATION_3_0.md).

## Validação e limites conhecidos

Os workflows do GitHub Actions verificam sintaxe, contratos, regressões simuladas, integração e renderização de smoke tests. Esses testes não comprovam inferência real de IA, desempenho térmico ou geração ponta a ponta em um aparelho Android. Antes de considerar uma instalação pronta para uso diário, faça uma produção real no Termux e assista ao MP4 completo.

O Release Gate pode bloquear uma produção que não atinja os critérios técnicos ou editoriais. Essa proteção é intencional: um MP4 existente não significa, por si só, que o vídeo foi aprovado para publicação.

## Testes locais

A partir da raiz do repositório:

```bash
python -m compileall -q .
python -m unittest discover -s tests -p "test_generated_shorts_*.py" -v
python -m unittest discover -s tests_generative_video -p "test_*.py" -v
python -m unittest discover -s tests_sim -p "test_*.py" -v
```

Consulte também os workflows em `.github/workflows/` para os comandos de validação usados no CI.
