import unittest

from script_claim_traceability import (
    MIN_SCRIPT_CLAIM_COVERAGE,
    ScriptClaimTraceabilityError,
    enforce_script_claim_traceability,
)
from script_fallback import (
    build_extractive_script,
    count_words,
    sentence_context_for_word_range,
    source_sentences,
)
from visual_query_guard import (
    build_query,
    build_visual_alternates,
    normalize_apollo_opening_scene,
    normalize_apollo_surface_step_scene,
    normalize_apollo_first_step_scene,
    normalize_apollo_sample_mass_scene,
    normalize_apollo_sample_return_scene,
    normalize_apollo_eagle_landing_time_scene,
    normalize_apollo_aldrin_followup_scene,
    normalize_apollo_collins_orbit_scene,
    normalize_cta_closing_visual,
)


SOURCE = (
    "Em 1959, um grupo de nove esquiadores iniciou uma expedição de inverno nos montes Urais, na União Soviética. "
    "Todos os integrantes possuíam experiência em excursões de esqui e expedições em montanhas. "
    "O grupo viajou de trem para Ivdel e chegou à cidade em 25 de janeiro. "
    "Depois, eles tomaram um caminhão para Vizhai e começaram a marcha em direção ao monte Otorten. "
    "No dia seguinte, Yuri Yudin voltou devido a problemas de saúde. "
    "Diários e câmeras encontrados no acampamento ajudaram a rastrear a rota dos viajantes. "
    "Em 31 de janeiro, os integrantes chegaram à beira de um morro e prepararam-se para escalá-lo. "
    "As equipes de busca encontraram o acampamento abandonado em fevereiro. "
    "As investigações posteriores reuniram registros dos viajantes, das condições meteorológicas e dos locais de busca. "
    "A cronologia exata dos acontecimentos permaneceu incerta enquanto as equipes examinavam os vestígios."
)



TOPIC = "O misterioso desaparecimento de Agatha Christie em 1926"
UNRELATED_SENTENCE = (
    "A autora publicou livros famosos e recebeu atenção dos leitores durante sua carreira."
)

APOLLO_LEAD_SOURCE = (
    "Apollo 11 foi um voo espacial tripulado norte-americano responsável pelo primeiro pouso na Lua em julho de 1969. "
    "Os astronautas Neil Armstrong e Buzz Aldrin alunissaram o módulo lunar Eagle, enquanto Michael Collins permaneceu no módulo de comando Columbia em órbita. "
    "Durante a atividade externa, os astronautas coletaram amostras de rochas, instalaram instrumentos científicos e registraram imagens antes de voltar ao módulo lunar. "
    "A equipe deixou a superfície e reencontrou Collins, depois retornou à Terra e amerissou no Oceano Pacífico após oito dias no espaço. "
    "A missão foi lançada pelo foguete Saturno V do Centro Espacial John F. Kennedy na Flórida em 16 de julho de 1969. "
    "A nave Apollo era formada por três partes: um módulo de comando com cabine para três astronautas, um módulo de serviço e um módulo lunar de dois estágios. "
    "Os astronautas viajaram por três dias até entrarem na órbita da Lua, e Armstrong e Aldrin depois pousaram em Mare Tranquillitatis. "
    "Os astronautas usaram o estágio de subida do módulo lunar para saírem da Lua e acoplarem com o Columbia. "
    "O Eagle foi abandonado antes de realizarem as manobras que os colocaram em uma trajetória de volta para a Terra. "
    "Eles retornaram em segurança e amerissaram no Oceano Pacífico após oito dias no espaço. "
    "A alunissagem foi transmitida ao vivo mundialmente pela televisão. "
    "Armstrong pisou na superfície lunar e falou palavras que ficaram famosas. "
    "A Apollo 11 encerrou a Corrida Espacial e realizou o objetivo nacional norte-americano. "
    "Os três astronautas foram recebidos com celebrações nos Estados Unidos e pelo mundo. "
    "== Antecedentes == "
    "As tecnologias e técnicas para o Programa Apollo foram desenvolvidas pelo Projeto Gemini. "
    "Apollo foi paralisada abruptamente depois do incêndio da Apollo 1 em janeiro de 1967. "
    "A Apollo 7 avaliou o módulo de comando e serviço em órbita terrestre."
)


TOPIC_SOURCE = " ".join([
    *([UNRELATED_SENTENCE] * 45),
    "Em dezembro de 1926, Agatha Christie desapareceu depois de deixar sua casa em Berkshire.",
    "Seu carro foi encontrado perto de Newlands Corner, em Surrey, e a polícia iniciou uma busca nacional.",
    "Investigadores, voluntários e jornais acompanharam a procura, enquanto diferentes pistas foram examinadas sem uma conclusão imediata.",
    "Onze dias depois, Agatha Christie foi localizada no Swan Hydropathic Hotel, em Harrogate, onde estava registrada como Teresa Neele.",
    "Christie nunca explicou publicamente todos os detalhes, e o episódio passou a ser conhecido como seu desaparecimento de 1926.",
    "A investigação recebeu ampla cobertura da imprensa britânica, mas nenhuma explicação definitiva foi oferecida na época.",
    "O caso permaneceu associado ao mistério sobre seu paradeiro durante os onze dias em que esteve ausente.",
])


class ScriptClaimTraceabilityTests(unittest.TestCase):
    def test_apollo_armstrong_first_human_beat_uses_post_eva_portrait(self):
        scene = {
            "segment": "Armstrong tornou-se o primeiro humano",
            "visual_context": (
                "Armstrong tornou-se o primeiro humano a pisar na superfície lunar."
            ),
            "query": "Apollo 11 historical location exterior historical scene illustration",
        }
        self.assertTrue(normalize_apollo_opening_scene(scene, "Apollo 11"))
        self.assertEqual(
            scene["query"],
            "File:AS11-37-5528 - Apollo 11 - Apollo 11 Mission image - Neil A. Armstrong inside the Lunar Module after EVA - NARA - 16683662.jpg",
        )
        self.assertIn("File:Apollo AS11-37-5528.jpg", scene["alt_queries"])
        self.assertIn("not a photograph of the exact first step", scene["visual_evidence_note"])

    def test_apollo_armstrong_and_aldrin_scene_uses_visor_reflection_photo(self):
        scene = {
            "segment": "astronautas Neil Armstrong e Buzz",
            "visual_context": (
                "Os astronautas Neil Armstrong e Buzz Aldrin alunissaram o módulo "
                "lunar Eagle em 20 de julho de 1969."
            ),
            "query": "Apollo 11 night sky documentary context historical scene illustration",
        }
        self.assertTrue(normalize_apollo_opening_scene(scene, "Apollo 11"))
        self.assertEqual(scene["query"], "File:A Man on the Moon, AS11-40-5903.png")
        self.assertIn(
            "File:A Man on the Moon, AS11-40-5903 (21039130393).jpg",
            scene["alt_queries"],
        )
        self.assertIn("Neil Armstrong", scene["visual_evidence_note"])
        self.assertIn("reflection", scene["visual_evidence_note"])

    def test_apollo_first_scene_uses_documented_translunar_earth_view(self):
        scene = {
            "segment": "Apollo 11 foi um voo",
            "visual_context": (
                "Apollo 11 foi um voo espacial tripulado norte-americano responsável "
                "pelo primeiro pouso na Lua."
            ),
            "query": "Apollo 11 archival documentary footage historical scene illustration",
        }
        self.assertTrue(normalize_apollo_opening_scene(scene, "Apollo 11"))
        self.assertEqual(
            scene["query"],
            "File:AS11-36-5375 - Apollo 11 - Apollo 11 Mission image - Earth view - NARA - 16683193.jpg",
        )
        self.assertIn("File:Apollo11-13.png", scene["alt_queries"])
        self.assertIn("translunar phase", scene["visual_evidence_note"])
        self.assertEqual(scene["location"], "translunar space between Earth and the Moon")

    def test_apollo_opening_scenes_use_crew_portrait_and_saturn_v_liftoff(self):
        crew = {
            "segment": "espacial tripulado norte-americano responsável pelo",
            "visual_context": (
                "Apollo 11 foi um voo espacial tripulado norte-americano responsável "
                "pelo primeiro pouso na Lua."
            ),
            "query": "Apollo 11 crewed American responsible first landing documentary archive",
        }
        launch = {
            "segment": "primeiro pouso na Lua Os",
            "visual_context": (
                "Apollo 11 foi um voo espacial tripulado norte-americano responsável "
                "pelo primeiro pouso na Lua."
            ),
            "query": "Apollo 11 space crewed American responsible first documentary archive",
        }
        self.assertTrue(normalize_apollo_opening_scene(crew, "Apollo 11"))
        self.assertTrue(normalize_apollo_opening_scene(launch, "Apollo 11"))
        self.assertEqual(crew["query"], "File:Apollo 11 Crew (black and white).jpg")
        self.assertEqual(launch["query"], "File:Apollo 11 Launch - GPN-2000-000629.jpg")
        self.assertNotEqual(crew["query"], launch["query"])
        self.assertIn("pre-mission crew portrait", crew["visual_evidence_note"])
        self.assertIn("not presented as an image of the landing itself", launch["visual_evidence_note"])

    def test_topic_fallback_prefers_article_lead_before_later_sections(self):
        result = build_extractive_script(APOLLO_LEAD_SOURCE, topic="Apollo 11")
        self.assertTrue(result.startswith("Apollo 11 foi um voo espacial"))
        self.assertIn("Neil Armstrong", result)
        self.assertIn("Buzz Aldrin", result)
        self.assertNotIn("Projeto Gemini", result)

    def test_scene_word_range_resolves_to_its_full_source_sentence(self):
        source = (
            "Apollo 11 foi um voo espacial. "
            "Neil Armstrong pousou no módulo Eagle."
        )
        self.assertEqual(
            sentence_context_for_word_range(source, 6, 11),
            "Neil Armstrong pousou no módulo Eagle.",
        )

    def test_free_visual_query_uses_topic_names_and_sentence_context(self):
        scene = {
            "main_subject": "video scene context",
            "segment": "Neil Armstrong e Buzz Aldrin",
            "visual_context": (
                "Apollo 11 levou Neil Armstrong e Buzz Aldrin até a Lua "
                "no módulo lunar Eagle."
            ),
        }
        query = build_query(scene, "Apollo 11")
        self.assertNotIn("video scene context", query.casefold())
        self.assertIn("Apollo 11", query)
        self.assertIn("Neil Armstrong", query)
        self.assertTrue("moon" in query.casefold() or "lunar" in query.casefold())


    def test_free_visual_query_translates_spatial_action_terms(self):
        context = (
            "Os astronautas usaram o estágio de subida do módulo lunar "
            "para saírem da Lua e acoplarem com o Columbia."
        )
        query = build_query(
            {"segment": "Os astronautas usaram o estágio", "visual_context": context},
            "Apollo 11",
        )
        self.assertIn("Apollo 11", query)
        self.assertIn("stage", query)
        self.assertIn("ascent", query)
        self.assertNotIn("usaram", query.casefold())

    def test_free_visual_alternates_target_lunar_module_and_moon_landing(self):
        context = (
            "Os astronautas Neil Armstrong e Buzz Aldrin alunissaram "
            "o módulo lunar Eagle em 20 de julho de 1969."
        )
        alternatives = build_visual_alternates(
            {"segment": "Aldrin alunissaram o módulo lunar", "visual_context": context},
            "Apollo 11",
        )
        self.assertIn("Apollo 11 lunar module Eagle", alternatives)
        self.assertIn("Apollo 11 moon landing", alternatives)

    def test_visual_alternates_cover_moonwalk_samples_and_command_module(self):
        walking = {
            "visual_context": (
                "Armstrong tornou-se o primeiro humano a pisar na superfície lunar "
                "e caminhou no solo da Lua."
            )
        }
        walking_alts = build_visual_alternates(walking, "Apollo 11")
        self.assertIn("Apollo 11 moon landing", walking_alts)
        self.assertIn("Apollo 11 Armstrong moonwalk", walking_alts)

        collection = {
            "visual_context": (
                "Os astronautas coletaram amostras de rochas lunares fora da espaçonave."
            )
        }
        collection_alts = build_visual_alternates(collection, "Apollo 11")
        self.assertIn("Apollo 11 lunar rock samples", collection_alts)

        command = {
            "visual_context": (
                "Michael Collins pilotou sozinho o módulo de comando Columbia na órbita da Lua."
            )
        }
        command_alts = build_visual_alternates(command, "Apollo 11")
        self.assertIn("Apollo 11 command module Columbia", command_alts)
        self.assertIn("Apollo 11 Michael Collins Columbia", command_alts)

        def test_comment_cta_uses_topic_specific_closing_visual_not_comment_search(self):
        scene = {
            "segment": "Qual detalhe mais chamou sua atenção? Comente.",
            "query": "Apollo 11 acha Comente",
            "main_subject": "video scene context",
        }
        changed = normalize_cta_closing_visual(scene, "Apollo 11")
        self.assertTrue(changed)
        self.assertEqual(
            scene["query"],
            "File:Apollo 11 lunar surface panoramic views (S69-44465).jpg",
        )
        self.assertEqual(
            scene["alt_queries"],
            [
                "File:Apollo 11 lunar surface panoramic views (S69-44464).jpg",
                "File:Apollo 11 lunar surface panoramic views (S69-44463).jpg",
                "File:Apollo 11 Mission image - Lunar surface and horizon (as11-40-5881).jpg",
            ],
        )
        self.assertEqual(scene["narrative_role"], "closing_visual")
        self.assertNotIn("comente", scene["query"].casefold())
        self.assertIn("not a social-media icon", scene["visual_evidence_note"])


    def test_unrelated_topic_cta_gets_archival_closing_visual(self):
        scene = {
            "segment": "What do you think? Let us know in the comments.",
            "query": "Dyatlov Pass comment below",
        }
        self.assertTrue(normalize_cta_closing_visual(scene, "Dyatlov Pass"))
        self.assertEqual(scene["query"], "Dyatlov Pass historical closing photograph")
        self.assertNotIn("comment", scene["query"].casefold())

    def test_apollo_first_surface_step_uses_archival_bootprint_image(self):
        scene = {
            "segment": "a pisar na superfície lunar seis horas depois já no",
            "visual_context": (
                "Armstrong tornou-se o primeiro humano a pisar na superfície lunar "
                "seis horas depois já no dia 21, seguido por Aldrin vinte minutos depois."
            ),
            "query": "Apollo 11 investigation documents archive historical scene illustration",
        }
        # The segment ending "seis horas depois" is the ladder/descent cue;
        # the first-step image is resolved from the shorter preceding clause.
        first_step = {
            **scene,
            "segment": "a pisar na superfície lunar",
        }
        self.assertTrue(normalize_apollo_surface_step_scene(first_step, "Apollo 11"))
        self.assertEqual(
            first_step["query"],
            "File:Close-up view of astronauts foot and footprint in lunar soil (as11-40-5880).jpg",
        )
        self.assertEqual(first_step["shot_type"], "closeup")
        self.assertIn("GPN-2001-000014", first_step["alt_queries"][0])
        self.assertIn("does not identify the boot as Armstrong's", first_step["visual_evidence_note"])
        self.assertNotIn("first_step", scene.get("apollo_surface_step_visual_normalized", ""))

    def test_apollo_first_step_time_cue_uses_lunar_module_ladder_queries(self):
        scene = {
            "segment": "seis horas depois já no",
            "visual_context": (
                "Armstrong tornou-se o primeiro humano a pisar na superfície lunar "
                "seis horas depois já no dia 21, seguido por Aldrin vinte minutos depois."
            ),
            "query": "Apollo 11 seis horas depois became first documentary archive",
        }
        self.assertTrue(normalize_apollo_first_step_scene(scene, "Apollo 11"))
        self.assertEqual(scene["query"], "Apollo 11 lunar module ladder descent")
        self.assertIn("Apollo 11 Eagle lunar module ladder", scene["alt_queries"])
        self.assertIn("Apollo 11 EVA lunar surface 1969", scene["alt_queries"])
        self.assertIn("exact first step", scene["visual_evidence_note"])

    def test_apollo_215kg_statistic_uses_lunar_sample_return_container(self):
        scene = {
            "segment": "21,5 quilogramas de",
            "visual_context": (
                "Os dois passaram por volta de duas horas e quinze minutos fora da "
                "espaçonave e coletaram 21,5 quilogramas de material para trazer de volta à Terra."
            ),
            "query": "Apollo 11 night sky documentary context historical scene illustration",
        }
        self.assertTrue(normalize_apollo_sample_mass_scene(scene, "Apollo 11"))
        self.assertEqual(
            scene["query"],
            "File:First Apollo 11 Sample Return Containers - Unloading - Lunar Receiving Lab (LRL) - MSC (S69-40110).jpg",
        )
        self.assertIn("File:Apollo 11 Moon rocks 1.jpg", scene["alt_queries"])
        self.assertEqual(scene["shot_type"], "medium")
        self.assertIn("not visually measured", scene["visual_evidence_note"])

    def test_apollo_sample_return_transition_uses_distinct_closeup_visual(self):
        scene = {
            "segment": "volta à Terra Michael",
            "visual_context": (
                "Os dois passaram por volta de duas horas e quinze minutos fora da "
                "espaçonave e coletaram 21,5 quilogramas de material para trazer de volta à Terra."
            ),
            "query": "Apollo 11 dois passaram duas horas quinze documentary archive",
        }
        self.assertTrue(normalize_apollo_sample_return_scene(scene, "Apollo 11"))
        self.assertEqual(
            scene["query"],
            "File:AS11-40-5964 (21037459754).jpg",
        )
        self.assertEqual(scene["shot_type"], "medium")
        self.assertEqual(
            scene["alt_queries"],
            [
                "File:AS11-40-5963 (21634064266).jpg",
                "File:LUNAR SAMPLES - APOLLO 11 (S69-40749).jpg",
                "File:Apollo 11 Moon rocks 1.jpg",
            ],
        )
        self.assertIn("AS11-40-5964", scene["visual_evidence_note"])
        self.assertIn("exact 21.5 kg", scene["visual_evidence_note"])

    def test_apollo_eagle_landing_timestamp_uses_lunar_module_surface_view(self):
        scene = {
            "segment": "Eagle em 20 de julho",
            "visual_context": (
                "Os astronautas Neil Armstrong e Buzz Aldrin alunissaram o módulo lunar "
                "Eagle em 20 de julho de 1969 às 20h17min UTC."
            ),
            "query": "Apollo 11 historical news archive historical scene illustration",
        }
        self.assertTrue(normalize_apollo_eagle_landing_time_scene(scene, "Apollo 11"))
        self.assertEqual(scene["query"], "Apollo 11 Eagle lunar module on the Moon")
        self.assertIn("Apollo 11 Eagle lunar module landing gear", scene["alt_queries"])
        self.assertIn("exact landing timestamp", scene["visual_evidence_note"])

    def test_apollo_aldrin_twenty_minute_cue_uses_nara_flag_photo(self):
        scene = {
            "segment": "vinte minutos depois Os dois",
            "visual_context": (
                "Armstrong tornou-se o primeiro humano a pisar na superfície lunar, "
                "seguido por Aldrin vinte minutos depois."
            ),
            "query": "Apollo 11 Buzz Aldrin on the lunar surface",
        }
        self.assertTrue(normalize_apollo_aldrin_followup_scene(scene, "Apollo 11"))
        self.assertEqual(
            scene["query"],
            "File:AS11-40-5875 - Apollo 11 - Apollo 11 Mission image - Astronaut Edwin Aldrin salutes the U.S. flag that has been placed on the moon - NARA - 16685052.jpg",
        )
        self.assertIn(
            "File:AS11-40-5874 - Apollo 11 - Apollo 11 Mission image",
            scene["alt_queries"][0],
        )
        self.assertIn("representative EVA context", scene["visual_evidence_note"])
        self.assertIn("not a frame from the exact twenty-minute interval", scene["visual_evidence_note"])


    def test_apollo_collins_orbit_scenes_use_five_distinct_archival_visuals(self):
        source = (
            "Michael Collins pilotou sozinho o módulo de comando e serviço Columbia "
            "na órbita da Lua enquanto seus companheiros estavam na superfície."
        )
        segments = [
            "Collins pilotou sozinho o",
            "módulo de comando e",
            "serviço Columbia na órbita",
            "da Lua enquanto seus",
            "companheiros estavam na superfície",
        ]
        scenes = []
        for segment in segments:
            scene = {
                "segment": segment,
                "visual_context": source,
                "main_subject": source,
                "query": "Apollo 11 historical scene illustration",
            }
            self.assertTrue(normalize_apollo_collins_orbit_scene(scene, "Apollo 11"))
            self.assertTrue(scene["apollo_collins_orbit_visual_normalized"])
            self.assertTrue(scene["visual_evidence_note"])
            scenes.append(scene)

        queries = [scene["query"] for scene in scenes]
        self.assertEqual(len(set(queries)), 5)
        self.assertEqual(
            queries,
            [
                "File:Apollo 11 CSM photographed from Lunar Module (AS11-37-5445).jpg",
                "File:Apollo 11 Command Service Module “Columbia” (CSM107) (51102281155).jpg",
                "File:Apollo 11 Mission image - View of Lunar Module separation from the Command Module (as11-44-6581).jpg",
                "File:AS11-44-6547.jpg",
                "File:Apollo 11 Lunar Module returning to CSM (AS11-44-6626).jpg",
            ],
        )
        self.assertIn("not asserted to be visible", scenes[0]["visual_evidence_note"])
        self.assertIn("preserved spacecraft artifact", scenes[1]["visual_evidence_note"])
        self.assertIn("Earthrise", scenes[3]["main_subject"])


    def test_traceable_script_is_preserved(self):
        script = (
            "Todos os integrantes possuíam experiência em excursões de esqui e expedições em montanhas. "
            "O grupo viajou de trem para Ivdel e chegou à cidade em 25 de janeiro. "
            "Comente o que acha!"
        )

        result, diagnostic = enforce_script_claim_traceability(script, SOURCE)

        self.assertEqual(result, script)
        self.assertFalse(diagnostic["fallback_used"])
        self.assertGreaterEqual(diagnostic["coverage"], MIN_SCRIPT_CLAIM_COVERAGE)

    def test_low_coverage_script_uses_a_source_extract_that_passes_the_same_checker(self):
        script = (
            "A expedição terminou em circunstâncias inexplicáveis. "
            "Teorias divergentes continuam sem comprovação e especialistas discordam sobre o ocorrido. "
            "Comente o que acha!"
        )

        result, diagnostic = enforce_script_claim_traceability(script, SOURCE)

        self.assertTrue(diagnostic["fallback_used"])
        self.assertLess(diagnostic["original_coverage"], MIN_SCRIPT_CLAIM_COVERAGE)
        self.assertGreaterEqual(diagnostic["coverage"], MIN_SCRIPT_CLAIM_COVERAGE)
        self.assertEqual(diagnostic["unsupported_sentences"], 0)
        self.assertTrue(105 <= count_words(result) <= 125)
        self.assertIn("Comente o que acha!", result)
        self.assertNotEqual(result, script)

    def test_blocks_when_source_has_no_extractable_word_window(self):
        with self.assertRaisesRegex(
            ScriptClaimTraceabilityError,
            "source_extract_window_unavailable",
        ):
            enforce_script_claim_traceability(
                "Uma história misteriosa ainda levanta muitas perguntas. Comente o que acha!",
                "O grupo chegou ao acampamento ao anoitecer.",
            )

    def test_topic_aware_fallback_searches_beyond_the_first_forty_sentences(self):
        result = build_extractive_script(
            TOPIC_SOURCE,
            topic=TOPIC,
            cta="Comente o que acha!",
        )

        self.assertTrue(105 <= count_words(result) <= 125)
        self.assertIn("Newlands Corner", result)
        self.assertIn("Teresa Neele", result)
        self.assertIn("desaparecimento de 1926", result)
        self.assertNotIn(UNRELATED_SENTENCE, result)

    def test_traceable_but_off_topic_script_is_replaced(self):
        result, diagnostic = enforce_script_claim_traceability(
            UNRELATED_SENTENCE,
            TOPIC_SOURCE,
            topic=TOPIC,
        )

        self.assertTrue(diagnostic["fallback_used"])
        self.assertEqual(diagnostic["fallback_reason"], "topic_mismatch")
        self.assertTrue(diagnostic["topic_relevant"])
        self.assertIn("Newlands Corner", result)
        self.assertIn("Teresa Neele", result)

    def test_topic_fallback_rejects_generic_bermuda_triangle_text_without_flight_19(self):
        generic_source = (
            "O Triângulo das Bermudas aparece em livros e relatos sobre o oceano. " * 14
        )

        result = build_extractive_script(
            generic_source,
            topic="O mistério do voo 19 e o Triângulo das Bermudas",
        )

        self.assertEqual(result, "")

    def test_topic_fallback_prefers_the_requested_flight_19_event(self):
        generic_source = (
            "O Triângulo das Bermudas aparece em livros e relatos sobre o oceano. " * 14
        )
        event_source = " ".join([
            "Em dezembro de 1945, cinco aviões da Marinha dos Estados Unidos, conhecidos como Voo 19, partiram da Flórida para um exercício de treinamento sobre o Atlântico.",
            "Durante a missão, os pilotos relataram dificuldades de navegação e incerteza sobre sua posição, enquanto as comunicações por rádio registravam tentativas de orientação.",
            "As aeronaves deveriam retornar à base, mas desapareceram durante o voo, e uma aeronave de busca enviada posteriormente também não voltou.",
            "O episódio passou a ser associado ao Triângulo das Bermudas, embora investigações tenham considerado fatores como condições meteorológicas, combustível e erros de navegação.",
            "Relatórios históricos descrevem o treinamento, as comunicações e as buscas realizadas pela Marinha, sem comprovar qualquer causa sobrenatural para os desaparecimentos.",
        ])

        result = build_extractive_script(
            generic_source + event_source,
            topic="O mistério do voo 19 e o Triângulo das Bermudas",
        )

        self.assertTrue(105 <= count_words(result) <= 125)
        self.assertIn("Voo 19", result)
        self.assertIn("1945", result)

    def test_topic_fallback_fails_closed_when_event_is_absent(self):
        with self.assertRaisesRegex(
            ScriptClaimTraceabilityError,
            "source_extract_topic_window_unavailable",
        ):
            enforce_script_claim_traceability(
                UNRELATED_SENTENCE,
                "A autora publicou livros famosos e recebeu atenção dos leitores durante sua carreira. " * 8,
                topic=TOPIC,
            )

    def test_inline_wikipedia_reference_sections_are_excluded_from_script_source(self):
        source = (
            TOPIC_SOURCE
            + " == Área do Triângulo == O artigo descreve a região. "
            + " == Ver também == "
            + ("Agatha Christie aparece em listas de livros e referências externas. " * 12)
            + " == Referências == Fonte bibliográfica sobre Agatha Christie."
        )

        sentences = source_sentences(source)
        cleaned = " ".join(sentences)

        self.assertIn("Newlands Corner", cleaned)
        self.assertIn("Teresa Neele", cleaned)
        self.assertNotIn("Área do Triângulo", cleaned)
        self.assertNotIn("Ver também", cleaned)
        self.assertNotIn("Referências", cleaned)
        self.assertNotIn("listas de livros", cleaned)
        self.assertNotIn("Fonte bibliográfica", cleaned)

    def test_required_coverage_remains_ninety_percent(self):
        self.assertEqual(MIN_SCRIPT_CLAIM_COVERAGE, 90.0)


if __name__ == "__main__":
    unittest.main()
