#!/usr/bin/env python3

import json
import os
import re
import sys
import time
from datetime import date

from scene_must_policy import normalize_visual_musts
from scene_segment_integrity import retain_source_ordered_scenes
from script_fallback import sentence_context_for_word_range
from visual_shot_policy import (
    fallback_shot,
    normalize_narrative_role,
    normalize_visual_mode,
    resolve_shot_type,
)

from gemini_runtime import generate_text
from runtime_config import env_short_id

BASE = os.path.abspath(
    os.path.expanduser(
        os.getenv("SHORTAUTOPRO_BASE", "~/ShortAutoPro")
    )
)
SHORT_ID = env_short_id()
ROTEIRO = os.path.join(BASE, "roteiros", f"short_{SHORT_ID}.txt")
KEYWORDS = os.path.join(BASE, "roteiros", f"keywords_{SHORT_ID}.txt")
MAPA = os.path.join(BASE, "roteiros", f"scene_map_{SHORT_ID}.json")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

try:
    QTD_CENAS = int(os.getenv("SHORT_QTD_CENAS", "24"))
except ValueError:
    QTD_CENAS = 24
QTD_CENAS = max(6, min(QTD_CENAS, 80))

if not os.path.isfile(ROTEIRO):
    sys.exit(f"ERRO: roteiro não encontrado: {ROTEIRO}")

try:
    with open(ROTEIRO, "r", encoding="utf-8") as f:
        roteiro = f.read().strip()
except Exception as exc:
    sys.exit(f"ERRO lendo roteiro: {exc}")

if not roteiro:
    sys.exit("ERRO: roteiro vazio.")


def extrair_palavras(texto):
    return re.findall(r"\b[\wÀ-ÿ'-]+\b", str(texto), flags=re.UNICODE)


def atomic_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(str(text))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def atomic_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


total_palavras = len(extrair_palavras(roteiro))


def chamar_gemini(prompt):
    return generate_text(
        prompt,
        temperature=0.15,
        max_output_tokens=max(2400, min(8192, QTD_CENAS * 160)),
        response_mime_type="application/json",
        component="Scene Director",
        api_key=GEMINI_KEY,
    )


def fallback_local_scenes(texto, quantidade):
    palavras = extrair_palavras(texto)
    if not palavras:
        return []

    quantidade = max(1, min(int(quantidade), len(palavras)))
    base = len(palavras) // quantidade
    resto = len(palavras) % quantidade
    try:
        with open(KEYWORDS, "r", encoding="utf-8") as handle:
            visual_queries = [" ".join(line.split()) for line in handle if line.strip()]
    except OSError:
        visual_queries = []

    style = os.getenv("SAP_STUDIO_STYLE", "documentary").strip().lower()
    style_terms = {
        "cinematic": "cinematic film still",
        "storytelling": "cinematic storytelling scene",
        "animation": "2D animated illustration",
        "anime": "anime style illustration",
        "cartoon": "cartoon illustration",
        "educational": "educational editorial illustration",
        "horror": "dark atmospheric cinematic scene",
        "mystery": "mysterious cinematic scene",
        "historical": "historical scene illustration",
        "nature": "nature visual scene",
        "technology": "technology visual scene",
        "minimal": "minimal editorial illustration",
    }
    suffix = style_terms.get(style, "documentary photography")
    cenas = []
    cursor = 0
    previous_shot = ""

    for indice in range(quantidade):
        tamanho = base + (1 if indice < resto else 0)
        word_start = cursor
        trecho_palavras = palavras[word_start:word_start + tamanho]
        cursor += tamanho
        word_end = cursor
        trecho = " ".join(trecho_palavras).strip()
        visual_context = sentence_context_for_word_range(texto, word_start, word_end) or trecho

        query = visual_queries[indice] if indice < len(visual_queries) else ""
        if not query:
            relevant = [word for word in trecho_palavras if len(word) > 4][:5]
            query = " ".join(relevant) or "documentary subject"
        if suffix.casefold() not in query.casefold():
            query = (query + " " + suffix).strip()
        query = " ".join(query.split()[:12])

        shot_type = fallback_shot(indice + 1, "environment", previous_shot)
        previous_shot = shot_type
        cenas.append(
            {
                "segment": trecho,
                "visual_context": visual_context,
                "query": query,
                "visual_mode": "environment",
                "shot_type": shot_type,
                "narrative_role": (
                    "hook" if indice == 0 else
                    "conclusion" if indice == quantidade - 1 else
                    "development"
                ),
                "must_have": [],
                "avoid": ["wrong person", "unrelated event"],
                "fallback_local": True,
                "must_policy": "NONE_LOCAL_FALLBACK",
            }
        )

    return cenas


prompt = f"""
Você é um diretor profissional de edição visual.\nESTILO VISUAL SOLICITADO: {os.getenv('SAP_STUDIO_STYLE', 'documentary')}. Use esse estilo em todas as buscas, sem alterar os fatos.

ROTEIRO FINAL:
========================
{roteiro}
========================

Divida o roteiro em EXATAMENTE {QTD_CENAS} segmentos semânticos consecutivos.
Para cada cena gere:
- segment: trecho correspondente do roteiro em português;
- query: busca visual em inglês, 4 a 9 palavras;
- visual_mode: uma destas categorias: environment, location, human_context, object, architecture, transport, document, evidence, map_context, archive, abstract_context;
- shot_type: um destes enquadramentos: wide, medium, closeup, detail, portrait, overhead;
- narrative_role: uma destas funções: hook, cold_open, context, development, evidence, escalation, reveal, turn, turning_point, climax, reflection, aftermath, conclusion, payoff, cta;
- must_have: 1 a 2 âncoras visuais concretas e simples, somente quando realmente essenciais;
- avoid: 0 a 5 termos que indicam mídia inadequada.

REGRAS DE RECUPERAÇÃO DE MÍDIA:
- prefira substantivos visíveis e pesquisáveis, como "paper", "document", "tent", "person", "car" ou "mountain";
- evite MUSTs compostos ou relacionais como "trousers pocket", "aged paper" e "dark fabric" quando um substantivo visual simples representar a cena;
- não transforme cor, material, época, posição, estado emocional ou relação espacial em MUST separado, salvo se for o fato visual central da cena;
- query pode descrever a composição completa, mas MUST deve servir como âncora verificável nos metadados reais de uma imagem;
- se não houver objeto concreto essencial, use must_have vazio em vez de inventar uma exigência difícil de comprovar;
- NÃO use qualificadores como cor, luminosidade, época ou tipo técnico como parte obrigatória de um MUST; prefira o objeto verificável: "aircraft" em vez de "single engine aircraft", "horizon" em vez de "dark horizon";
- a política determinística pode normalizar apenas qualificadores visuais não essenciais conhecidos; a mídia continua obrigada a comprovar cada âncora resultante nos metadados reais;
- nunca relaxe um MUST na etapa de validação só para aceitar uma imagem sem evidência.

REGRAS:
- preserve a ordem original;
- não invente fatos nem altere a narrativa;
- segment deve usar somente conteúdo do roteiro;
- query deve ser concretamente visível;
- escolha visual_mode pelo assunto visual principal real da cena, não pelo estilo do canal;
- escolha shot_type para a composição específica da cena; varie enquadramentos neutros consecutivos, mas mantenha portrait em pessoas e detail/overhead quando a cena exige leitura de evidência;
- narrative_role deve descrever a função narrativa do trecho, sem criar acontecimentos;
- vídeos sobre temas variados podem usar estilos diferentes; não force todas as cenas a parecer documentário;
- não represente CTA com celular, like, subscribe ou comentário;
- a última cena fecha visualmente a história.

RESPONDA SOMENTE JSON VÁLIDO:
{{"scenes":[{{"segment":"trecho","query":"visual search","visual_mode":"environment","shot_type":"wide","narrative_role":"hook","must_have":["term"],"avoid":["term"]}}]}}
O array deve conter EXATAMENTE {QTD_CENAS} itens.
"""

print()
print("================================")
print("SCENE DIRECTOR V6.8")
print("================================")
print(f"ID: {SHORT_ID}")
print(f"Palavras: {total_palavras}")
print(f"Cenas: {QTD_CENAS}")
print()

scenes = []
try:
    bruto = chamar_gemini(prompt)
    bruto = bruto.replace("```json", "").replace("```", "").strip()
    dados = json.loads(bruto)
    if isinstance(dados, dict) and isinstance(dados.get("scenes"), list):
        scenes = [item for item in dados.get("scenes", []) if isinstance(item, dict)]
except Exception as exc:
    print(
        "SCENE_DIRECTOR_AI=FALLBACK_LOCAL "
        f"{type(exc).__name__}:{str(exc)[:180]}"
    )

if not scenes:
    print(
        "SCENE_DIRECTOR_FALLBACK=LOCAL_SEMANTIC_SPLIT "
        f"target={QTD_CENAS}"
    )
    scenes = fallback_local_scenes(roteiro, QTD_CENAS)

if not scenes:
    sys.exit("ERRO: Scene Director não conseguiu criar cenas locais.")

scene_count_original = len(scenes)
recovery_actions = []


def clean_list(value, limit):
    if not isinstance(value, list):
        return []
    saida = []
    vistos = set()
    for x in value:
        x = str(x).strip()
        key = x.casefold()
        if x and key not in vistos:
            vistos.add(key)
            saida.append(x)
    return saida[:limit]


def split_scene(item):
    palavras = extrair_palavras(item.get("segment", ""))
    if len(palavras) < 4:
        return None
    meio = max(2, len(palavras) // 2)
    esquerda = " ".join(palavras[:meio]).strip()
    direita = " ".join(palavras[meio:]).strip()
    if not esquerda or not direita:
        return None

    comum = {
        k: v
        for k, v in item.items()
        if k not in {"segment", "scene", "words", "weight"}
    }
    a = dict(comum)
    b = dict(comum)
    a["segment"] = esquerda
    b["segment"] = direita
    a["query"] = str(item.get("query", "")).strip() or "documentary detail scene"
    b["query"] = a["query"]
    a["must_have"] = clean_list(item.get("must_have", []), 3)
    b["must_have"] = list(a["must_have"])
    a["avoid"] = clean_list(item.get("avoid", []), 5)
    b["avoid"] = list(a["avoid"])
    a["recovery_6_7"] = "split_left"
    b["recovery_6_7"] = "split_right"
    return a, b


def merge_pair(a, b):
    segmento = (
        str(a.get("segment", "")).strip()
        + " "
        + str(b.get("segment", "")).strip()
    ).strip()
    query = (
        str(a.get("query", "")).strip()
        or str(b.get("query", "")).strip()
        or "documentary scene"
    )
    must = clean_list(
        (a.get("must_have", []) if isinstance(a.get("must_have"), list) else [])
        + (b.get("must_have", []) if isinstance(b.get("must_have"), list) else []),
        3,
    )
    avoid = clean_list(
        (a.get("avoid", []) if isinstance(a.get("avoid"), list) else [])
        + (b.get("avoid", []) if isinstance(b.get("avoid"), list) else []),
        5,
    )
    merged = dict(a)
    contexts = []
    for value in (a.get("visual_context"), b.get("visual_context")):
        value = str(value or "").strip()
        if value and value not in contexts:
            contexts.append(value)
    merged.update({
        "segment": segmento,
        "visual_context": " ".join(contexts),
        "query": query,
        "must_have": must,
        "avoid": avoid,
        "recovery_6_7": "merged_adjacent",
    })
    return merged


scenes, trailing_scenes_dropped, source_order_valid = retain_source_ordered_scenes(
    roteiro,
    scenes,
)
if source_order_valid:
    if trailing_scenes_dropped:
        recovery_actions.append({
            "action": "drop_trailing_non_script_scenes",
            "count": trailing_scenes_dropped,
        })
        print(
            "SCENE_DIRECTOR_TRAILING_FILLER_DROPPED="
            f"{trailing_scenes_dropped}"
        )
else:
    print(
        "SCENE_DIRECTOR_AI=REJECTED "
        "reason=scene_segments_not_exact_ordered_script_coverage"
    )
    scenes = fallback_local_scenes(roteiro, QTD_CENAS)
    recovery_actions.append({
        "action": "deterministic_lossless_rebuild",
        "reason": "scene_segments_not_exact_ordered_script_coverage",
    })

if not scenes:
    sys.exit("ERRO: não foi possível reconstruir cenas a partir do roteiro.")

while len(scenes) < QTD_CENAS:
    candidatos = sorted(
        range(len(scenes)),
        key=lambda i: len(extrair_palavras(scenes[i].get("segment", ""))),
        reverse=True,
    )
    recuperou = False
    for indice in candidatos:
        dividido = split_scene(scenes[indice])
        if not dividido:
            continue
        scenes[indice:indice + 1] = list(dividido)
        recovery_actions.append({"action": "split", "index": indice + 1})
        recuperou = True
        break
    if not recuperou:
        sys.exit(
            f"ERRO: não foi possível completar {QTD_CENAS} cenas sem inventar texto."
        )

while len(scenes) > QTD_CENAS:
    melhor_indice = None
    melhor_tamanho = None
    for i in range(len(scenes) - 1):
        tamanho = (
            len(extrair_palavras(scenes[i].get("segment", "")))
            + len(extrair_palavras(scenes[i + 1].get("segment", "")))
        )
        if melhor_tamanho is None or tamanho < melhor_tamanho:
            melhor_tamanho = tamanho
            melhor_indice = i
    if melhor_indice is None:
        sys.exit("ERRO: não foi possível consolidar cenas excedentes.")
    merged = merge_pair(scenes[melhor_indice], scenes[melhor_indice + 1])
    scenes[melhor_indice:melhor_indice + 2] = [merged]
    recovery_actions.append({"action": "merge", "index": melhor_indice + 1})

if len(scenes) != QTD_CENAS:
    sys.exit(f"ERRO: Scene Director terminou com {len(scenes)} cenas.")

resultado = []
soma_pesos = 0
previous_shot = ""

for numero, item in enumerate(scenes, start=1):
    trecho = str(item.get("segment", "")).strip()
    busca = str(item.get("query", "")).strip().lstrip("[").rstrip("]").strip()
    must_raw = clean_list(item.get("must_have", []), 3)
    must_have, must_normalizations = normalize_visual_musts(must_raw)
    if must_normalizations:
        recovery_actions.extend({"action": "normalize_visual_must", "scene": numero, **event} for event in must_normalizations)
        print(f"SCENE_MUST_NORMALIZED scene={numero} count={len(must_normalizations)}")
    avoid = clean_list(item.get("avoid", []), 5)

    if not trecho:
        sys.exit(f"ERRO: cena {numero} sem segmento.")
    if not busca:
        sys.exit(f"ERRO: cena {numero} sem busca.")

    visual_mode = normalize_visual_mode(item.get("visual_mode")) or "environment"
    shot_type = resolve_shot_type(
        item.get("shot_type"),
        "",
        numero,
        visual_mode,
        previous_shot,
    )
    previous_shot = shot_type
    narrative_role = normalize_narrative_role(
        item.get("narrative_role"),
        numero,
        QTD_CENAS,
    )

    qtd = max(1, len(extrair_palavras(trecho)))
    soma_pesos += qtd
    resultado.append({
        "scene": numero,
        "segment": trecho,
        "visual_context": str(item.get("visual_context", "")).strip(),
        "query": busca,
        "visual_mode": visual_mode,
        "shot_type": shot_type,
        "narrative_role": narrative_role,
        "must_have": [x.lower() for x in must_have],
        "avoid": [x.lower() for x in avoid],
        "words": qtd,
    })

if soma_pesos <= 0:
    sys.exit("ERRO: Scene Director gerou peso total inválido.")

for item in resultado:
    item["weight"] = item["words"] / soma_pesos

saida = {
    "short_id": SHORT_ID,
    "total_script_words": total_palavras,
    "mapped_words": soma_pesos,
    "scene_count": QTD_CENAS,
    "scene_count_original": scene_count_original,
    "scene_recovery_6_7": recovery_actions,
    "scene_director_version": "6.8",
    "scenes": resultado,
}

atomic_json(MAPA, saida)
atomic_text(KEYWORDS, "\n".join(item["query"] for item in resultado) + "\n")

print()
print("================================")
print("VISUAL RELEVANCE MAP CRIADO!")
print("================================")
print(f"SCENE COUNT ORIGINAL: {scene_count_original}")
print(f"RECOVERY ACTIONS: {len(recovery_actions)}")
print(f"SCENE COUNT FINAL: {len(resultado)}/{QTD_CENAS}")
print(f"Mapa: {MAPA}")
print()
