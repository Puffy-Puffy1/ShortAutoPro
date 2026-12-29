# Perfis criativos do ShortAutoPro Studio

Este documento descreve os perfis nativos **vox_explainer**, **paper** e **one_take**. Os nomes aparecem em diferentes catálogos de skills e não identificam, por si só, um único repositório ou arquivo SKILL.md. Por isso, o ShortAutoPro não baixa nem executa instruções de terceiros por nome: implementa perfis próprios sobre seu pipeline canônico.

## Arquitetura comum

Todos os perfis seguem o mesmo caminho:

main.py studio → direção de roteiro/cenas → Media Engine V2 (assets e proveniência) → Motion Director → áudio/legendas → Render V2 (timeline congelada) → FFmpeg no Termux ou Remotion no desktop → FFprobe/QA/Release Gate.

O estilo é gravado no job, manifesto e timeline. Uma retomada com o mesmo SHORT_ID não pode trocar silenciosamente o perfil: o Render V2 bloqueia a divergência e pede uma nova produção. Nenhum perfil altera o roteiro aprovado nem cria fatos, métricas ou citações.

## Vox Explainer

**Uso:** explicar uma pergunta ou ideia em um Short com hierarquia editorial, evidências visuais e texto de apoio.

Implementação atual:
- consultas visuais orientadas a explicadores e evidências;
- movimento de câmera moderado, com aproximação em cenas de documento/evidência;
- título e eyebrow extraídos do próprio segmento de roteiro aprovado;
- faixa editorial azul-marinho/amarela e legenda ASS temática;
- montagem no mesmo renderizador e mesmos gates.

**Limite atual:** é uma direção editorial para mídia adquirida e validada, não um gerador de animações vetoriais completas, mapas desenhados do zero, contadores ou keyframes de IA. Não exige uma API nova nem serviço pago.

## Paper

**Uso:** dar uma aparência de colagem/diorama de papel ao Short.

Implementação atual:
- direção de mídia com termos de paper-cut/diorama;
- painel de papel creme, faixa de cor, sombra e tipografia escura;
- wipe entre cenas e legenda com estilo correspondente;
- renderização nos backends existentes.

**Limite atual:** ainda não reconstrói automaticamente cada fotografia como personagem recortado em camadas independentes, com articulações, sombras físicas e stop-motion de 12 fps. O visual de papel é aplicado ao material visual existente; não cria novos personagens ou objetos ilustrados automaticamente. Os perfis aceitam 30, 45 e 60 segundos.

## One Take

**Uso:** reduzir a sensação de slideshow e dar continuidade ao movimento de câmera entre cenas.

Implementação atual:
- caminho global de zoom/pan calculado a partir do progresso total da timeline;
- os valores de fim de uma cena coincidem com os valores de início da seguinte;
- cenas sobrepostas por dissolvência;
- a mesma timeline é consumida por FFmpeg e Remotion.

**Limite atual:** é uma edição de plano-sequência simulado, não uma gravação literal sem cortes nem uma reconstrução 3D do espaço. A mudança de uma imagem/footage para outra ainda é percebida durante a dissolvência.

## Compatibilidade e custo

| Ambiente | Renderizador | Perfil |
|---|---|---|
| Android/Termux | FFmpeg | Os três perfis |
| Linux/desktop | Remotion | Os três perfis |

Os perfis são apenas para Shorts; o Studio continua a usar os estilos existentes para vídeos longos. Não adicionam chaves de API, serviços de geração pagos ou dependências externas. A voz continua a usar Piper por padrão; Edge TTS permanece opcional e online.

O código de uma skill chamada One Take disponível publicamente sob licença não comercial não foi copiado para o ShortAutoPro. O perfil deste projeto é uma implementação independente do movimento contínuo. Da mesma forma, nenhum SKILL.md, template, personagem, imagem de demonstração ou ativo proprietário foi incluído no repositório.

## Uso

\`\`\`bash
python main.py studio --format short --duration 45 --theme "como funciona a energia solar" --style vox_explainer
python main.py studio --format short --duration 30 --theme "como funciona uma usina" --style paper
python main.py studio --format short --duration 45 --theme "apresentação de produto" --style one_take
\`\`\`

O painel interativo também oferece os três nomes de estilo. Para trocar o estilo de uma produção, inicie uma nova execução e use um novo SHORT_ID.
