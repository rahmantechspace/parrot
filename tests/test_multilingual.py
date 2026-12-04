"""Multilingual behaviour: detection, wake phrase, cleanup/quick path safety, classification, actions, voice routing.

Supported: en + hi, es, fr, ru, zh, uk, pl, hu, ro, de, te, ta (Hindi/Telugu/Tamil also romanized:
Hinglish, Tenglish, Tanglish). Arabic is unsupported but must not be damaged. Everything here is offline.
"""

import threading

import numpy as np
import pytest

from parrot.apps import AppContext
from parrot.backend.core import actions, assistant, cleanup, dictionary, lang
from parrot.backend.prompts.answers import answer_system_prompt
from parrot.backend.prompts.dictation import ROMANIZED_INSTRUCTION, polish_prompt
from parrot.backend.voice.stt import hygiene
from parrot.backend.voice.tts import audio_codec as tts_cloud
from parrot.backend.voice.tts import speech_text as voice

# --------------------------------------------------------------------------- lang.detect

DETECT = {
    "en": ["This is a simple test of the dictation app.", "Can you send me the report by Friday?"],
    "es": ["Por favor, envíame el informe antes del viernes.", "¿Cuál es la capital de Australia?", "Gracias"],
    "fr": ["Merci pour ton message, je te réponds ce soir.", "On se retrouve à Lyon demain.", "Merci"],
    "de": ["Bitte schick mir den Bericht bis Freitag.", "Wir treffen uns morgen in Berlin", "Danke schön"],
    "pl": ["Proszę, wyślij mi raport do piątku.", "Spotkanie jest jutro w Krakowie", "Nie wiem"],
    "hu": ["Kérlek, küldd el a jelentést péntekig.", "A találkozó holnap lesz Budapesten", "Köszönöm szépen"],
    "ro": ["Te rog să îmi trimiți raportul până vineri.", "Capitala Australiei este Canberra.", "Mulțumesc"],
    "ru": ["Спасибо за помощь, я пришлю документы завтра.", "Что ты делаешь сегодня?", "Спасибо"],
    "uk": ["Будь ласка, надішли мені звіт до пʼятниці.", "Що ти робиш сьогодні?", "Дякую"],
    "zh": ["请把最新的项目报告发给我。", "澳大利亚的首都是哪里？", "那個我們明天在北京開會"],
    "hi": ["कृपया मुझे आज शाम तक रिपोर्ट भेज दीजिए।", "ऑस्ट्रेलिया की राजधानी क्या है?"],
    "te": ["దయచేసి ఈ రోజు సాయంత్రంలోగా రిపోర్ట్ పంపండి.", "ఆస్ట్రేలియా రాజధాని ఏమిటి?",
           "Manam repu Vijayawada lo kaludam.", "Nenu repu office ki late ga vastanu"],
    "ta": ["நான் நாளைக்கு காலையில பார்க்கிறேன்.", "ஆஸ்திரேலியாவின் தலைநகரம் எது?",
           "Naan naalaikku Coimbatore-il sandhippom.", "Enna panra, office-ku late-a varuven"],
    "hi_roman": ["Meeting kal 4 baje hai, sabko inform kar dena.", "yaar main aaj office se jaldi niklunga",
                 "isko formal bana do"],
}


@pytest.mark.parametrize("code,text", [(c, t) for c, ts in DETECT.items() for t in ts])
def test_detect(code, text):
    assert lang.detect(text) == code.split("_")[0]


def test_romanized():
    assert lang.detect("Meeting kal 4 baje hai, sabko inform kar dena.") == "hi"
    assert lang.detect("Manam repu Vijayawada lo kaludam.") == "te"
    assert lang.detect("I will call you tomorrow") == "en"
    for t in ["I have to go to the office today", "So, like, the meeting is at four", "Do it now please"]:
        assert lang.detect(t) == "en", t


@pytest.mark.parametrize("text", ["", "   ", "12345 !!", "Parrot", "こんにちは", "안녕하세요",
                                  "Isto é muito bom, obrigado.", "یہ بہت اچھا ہے، شکریہ", "এটা একটা পরীক্ষা",
                                  "شكرا على مساعدتك، سأرسل لك الملفات غدا."])
def test_detect_unsure_or_unsupported_is_none(text):
    assert lang.detect(text) is None


def test_detect_unsupported_on_request_and_never_raises():
    assert lang.detect("Isto é muito bom, obrigado.", include_unsupported=True) == "pt"
    assert lang.detect("یہ بہت اچھا ہے", include_unsupported=True) == "ur"
    assert lang.detect("هذا جيد جدا", include_unsupported=True) == "ar"
    assert lang.detect(None) is None


def test_ukrainian_vs_russian():
    assert lang.detect("Привіт, як справи?") == "uk"
    assert lang.detect("Привет, как дела?") == "ru"
    assert lang.detect("Це дуже добре") == "uk"
    assert lang.detect("Это очень хорошо") == "ru"


def test_script_and_names_and_punct():
    assert lang.script_of("Hello мир мир мир") == "Cyrillic"
    assert lang.script_of("嘿，Parrot") == "Han"                  # Han characters weigh more than letters
    assert lang.script_of("hello") == "Latin" and lang.script_of("123") is None
    assert lang.name("uk") == "Ukrainian" and lang.name("xx") == "xx"
    assert (lang.end_punct("hi"), lang.end_punct("zh"), lang.end_punct("de")) == ("।", "。", ".")
    assert lang.script("te") == "Telugu" and lang.script("ta") == "Tamil" and lang.name("ta") == "Tamil"
    assert lang.script("uk") == "Cyrillic" and lang.script("hu") == "Latin"


def test_resolve_with_spoken_languages():
    s = {"spoken_languages": ["en", "uk"]}
    assert lang.resolve("Привет, как дела?", s) == "uk"          # Whisper wrote Ukrainian speech as Russian
    assert lang.resolve("Привет, как дела?", {}) == "ru"
    assert lang.resolve("یہ کیا ہے", {"spoken_languages": "en, hi"}) == "hi"   # Hindi in Urdu script
    assert lang.resolve("Das ist gut", s) == "de"                 # Latin text: never remapped
    assert lang.spoken_languages({"spoken_languages": "en, uk, xx"}) == ["en", "uk"]


def test_lcid_matches():
    assert lang.lcid_matches("en", "409;9")
    assert lang.lcid_matches("de", "407") and lang.lcid_matches("es", "c0a") and lang.lcid_matches("zh", "804")
    assert lang.lcid_matches("uk", "422") and lang.lcid_matches("te", "44a") and lang.lcid_matches("ta", "449")
    assert not lang.lcid_matches("ar", "401")
    assert not lang.lcid_matches("fr", "409") and not lang.lcid_matches("fr", "") and not lang.lcid_matches(None, "40c")


# --------------------------------------------------------------------------- wake phrase

WAKE = {
    "Hey Parrot, make this formal": "make this formal",
    "Oye Parrot, ¿qué hora es?": "¿qué hora es?",
    "Hé Parrot, rends ça plus formel": "rends ça plus formel",
    "Éparote, quelle est la capitale": "quelle est la capitale",
    "Hallo Parrot, was ist das?": "was ist das?",
    "Hej Parrot, co to jest?": "co to jest?",
    "Szia Parrot, mi ez?": "mi ez?",
    "Hei Parrot, ce este?": "ce este?",
    "Ei, parot, care este capitala Australiei?": "care este capitala Australiei?",
    "Эй, Паррот, сделай короче": "сделай короче",
    "Привіт, Parrot, що це?": "що це?",
    "Гей, Паррот, зроби": "зроби",
    "嘿，Parrot，把这个改正式一点": "把这个改正式一点",
    "嘿,Parrot澳大利亚的首都是哪里?": "澳大利亚的首都是哪里?",
    "嘿，鹦鹉，今天几号": "今天几号",
    "अरे पैरेट अस्ट्रेलिया की राजधानी क्या है?": "अस्ट्रेलिया की राजधानी क्या है?",
    "हे पैरट, यह क्या है": "यह क्या है",
    "హే పారట్, ఆస్ట్రేలియా రాజధాని ఏమిటి?": "ఆస్ట్రేలియా రాజధాని ఏమిటి?",
    "హాయ్ పారట్ ఇది ఏంటి": "ఇది ఏంటి",
    "Hey Parrot, Australia Rajazani Yemiti?": "Australia Rajazani Yemiti?",
    "ஹே பேரெட்! ஆச்சுரேலியாவின் தலை நாறாய் எது?": "ஆச்சுரேலியாவின் தலை நாறாய் எது?",
    "ஹாய் பாரட், இது என்ன?": "இது என்ன?",
    "Hey Parrot, isko formal bana do": "isko formal bana do",
    "hey parrot.": "",
    "Hallo Parrot!": "",
}


# "Parrot" as speech-to-text mishears it: accepted only when the wake word started the recording
MISHEARD = {
    "Hej parod, jaka jest stolica": "jaka jest stolica",
    "Эй, пород, какая столица Австралии?": "какая столица Австралии?",
    "Привіт, Парад, яка столиця Австралії.": "яка столиця Австралії.",
    "hi pirate do it": "do it",
    "Hey parents, make this formal": "make this formal",
}


@pytest.mark.parametrize("text,command", list(WAKE.items()))
def test_wake_phrase_variants(text, command):
    assert lang.split_wake_phrase(text) == command
    assert lang.split_wake_phrase(text, called=True) == command


@pytest.mark.parametrize("text,command", list(MISHEARD.items()))
def test_misheard_wake_phrase_counts_only_when_parrot_was_called(text, command):
    assert lang.split_wake_phrase(text, called=True) == command
    assert lang.split_wake_phrase(text) is None


@pytest.mark.parametrize("text", [
    "Hi Barrett, thanks for the update.", "Hello parents, the school trip is on Friday.",
    "OK, parents need to sign the form by Monday.", "Oh, parents are coming this weekend.",
    "Hey Barot, can you send the file", "OK, Beret is fine", "Привет, парад начнётся в десять",
    "Ebert said the film was good", "Hebert will join at three"])
def test_a_greeting_to_a_person_is_dictation_not_the_wake_phrase(text):
    assert lang.split_wake_phrase(text) is None


@pytest.mark.parametrize("text", ["He parrots everything I say", "Oye, pero no me dijiste", "Hallo Peter, wie geht's",
                                  "Hej, jak się masz", "Привіт, як справи", "Hello there", "嘿，你好", "", None])
def test_no_wake_phrase(text):
    assert lang.split_wake_phrase(text) is None


# --------------------------------------------------------------------------- engine: cleanup, quick path, filters

def test_basic_cleanup_language_fillers():
    assert cleanup.basic_cleanup("euh je pense que oui") == "je pense que oui"
    assert cleanup.basic_cleanup("Äh, ich glaube, das passt.") == "ich glaube, das passt."
    assert cleanup.basic_cleanup("Yyy, myślę że tak") == "myślę że tak"
    assert cleanup.basic_cleanup("Ööö, szerintem igen") == "szerintem igen"
    assert cleanup.basic_cleanup("Ăă, cred că da") == "cred că da"
    assert cleanup.basic_cleanup("э-э, я думаю") == "я думаю"
    assert cleanup.basic_cleanup("呃，我觉得可以") == "我觉得可以"
    assert cleanup.basic_cleanup("Это тест , да ?") == "Это тест, да?"
    assert cleanup.basic_cleanup("um, so, the plan") == "so, the plan"


@pytest.mark.parametrize("text", ["Eu comprei um carro novo", "Isto é um teste", "我们明天在上海开会。",
                                  "मैं कल मुंबई जा रहा हूँ।", "هل يمكنك أن ترسل الملف؟", "Він прийде завтра",
                                  "నేను రేపు వస్తాను", "நான் நாளைக்கு வருவேன்", "Main kal aaunga",
                                  "Ez egy teszt", "Er kommt morgen", "Heute ist Dienstag"])
def test_basic_cleanup_does_not_damage_other_languages(text):
    assert cleanup.basic_cleanup(text) == text


def test_quick_format_non_latin_and_diacritics():
    assert cleanup.quick_format("好的谢谢") == "好的谢谢。"
    assert cleanup.quick_format("ठीक है") == "ठीक है।"
    assert cleanup.quick_format("شكرا جزيلا") == "شكرا جزيلا."          # unsupported, but not mangled
    assert cleanup.quick_format("చాలా థాంక్స్") == "చాలా థాంక్స్."
    assert cleanup.quick_format("romba thanks da") == "Romba thanks da."        # Tanglish ends like English
    assert cleanup.quick_format("спасибо большое") == "Спасибо большое."
    assert cleanup.quick_format("дякую дуже") == "Дякую дуже."
    assert cleanup.quick_format("köszönöm szépen") == "Köszönöm szépen."
    assert cleanup.quick_format("mulțumesc mult") == "Mulțumesc mult."
    assert cleanup.quick_format("好的谢谢。") == "好的谢谢。"                       # already punctuated
    chat = {"id": "chat"}
    assert cleanup.quick_format("好的谢谢。", chat) == "好的谢谢"
    assert cleanup.quick_format("ठीक है।", chat) == "ठीक है"


@pytest.mark.parametrize("text", [
    "今天下午三点我们在会议室开会讨论项目",          # long Chinese: one "word" but many characters
    "好的，不对，是明天", "no, espera, mañana", "non, attends, demain", "nein, warte, morgen",
    "nie, czekaj, jutro", "nem, várj, holnap", "nu, stai, mâine", "нет, подожди, завтра", "ні, зачекай, завтра",
    "नहीं, रुको, कल", "äh okay danke", "euh merci", "o sea gracias", "కాదు, ఆగు, రేపు", "కాదు కాదు రేపు",
    "இல்லை, இரு, நாளைக்கு", "இல்ல இல்ல நாளைக்கு", "kal 3 baje, nahi nahi, 4 baje"])
def test_quick_format_leaves_corrections_and_fillers_to_ai(text):
    assert cleanup.quick_format(text) is None


def test_hallucination_filter_keeps_non_latin_text():
    for t in ["Привет", "谢谢", "नमस्ते दोस्तों", "مرحبا", "Дякую", "Cześć", "こんにちは"]:
        assert not hygiene.is_hallucination(t)
    assert hygiene.is_hallucination("Thank you.") and hygiene.is_hallucination(" . ")


def test_noise_phrases_specific_only():
    keep = ["字幕太小了。", "Untertitel sind zu klein", "Продолжение разговора завтра", "Napisy są za małe"]
    for t in keep:
        assert hygiene.strip_noise_phrases(t) == t
    for t in ["字幕由Amara.org社区提供", "Продолжение следует...", "Untertitelung des ZDF, 2020",
              "Sous-titres réalisés par la communauté d'Amara.org", "ترجمة نانسي قنقر",
              "Napisy stworzone przez społeczność Amara.org", "Субтитры сделал DimaTorzok",
              "Subtítulos realizados por la comunidad de Amara.org"]:
        assert hygiene.strip_noise_phrases(t) == "", t


def test_snippets_match_in_other_scripts():
    snips = [{"trigger": "моя почта", "text": "me@example.com"}, {"trigger": "我的邮箱", "text": "zh@example.com"}]
    assert dictionary.match_snippet("Моя почта.", snips) == "me@example.com"
    assert dictionary.match_snippet("我的邮箱。", snips) == "zh@example.com"


def test_learning_and_replacements_in_chinese_and_hindi():
    assert dictionary.learn_from_edit("我明天去北经开会", "我明天去北京开会") == [{"from": "北经", "to": "北京"}]
    assert dictionary.learn_from_edit("मैं कल दिल्ली जाऊँगा", "मैं कल मुंबई जाऊँगा") == [{"from": "दिल्ली", "to": "मुंबई"}]
    assert dictionary.apply_replacements("我明天去北经开会", [{"from": "北经", "to": "北京"}]) == "我明天去北京开会"
    assert dictionary.apply_replacements("Привет Вася и Васята", [{"from": "Вася", "to": "Василий"}]) == \
        "Привет Василий и Васята"


def test_polish_prompt_language_rules():
    base = polish_prompt(None, {}, {"remove_fillers": True}, "Notepad")
    assert "NEVER translate" in base and "native script" in base
    uk = polish_prompt(None, {}, {"remove_fillers": True}, "Notepad", language="uk")
    assert "Ukrainian" in uk and "зачекай" in uk
    zh = polish_prompt(None, {}, {}, "Notepad", language="zh")
    assert "，。？！" in zh and "不对" in zh
    for code in ("hi", "es", "fr", "ru", "pl", "hu", "ro", "de", "te", "ta"):
        assert lang.name(code) in polish_prompt(None, {}, {}, "x", language=code)
    spoken = polish_prompt(None, {}, {"spoken_languages": ["en", "uk"]}, "x", language="uk")
    assert "written as Russian" in spoken
    te = polish_prompt(None, {}, {}, "x", language="te")
    assert "Tenglish" in te and "కాదు, ఆగు" in te and "CODE-SWITCHING" in te
    assert "Tanglish" in polish_prompt(None, {}, {}, "x", language="ta")
    fixed = polish_prompt(None, {}, {"output_language": "German"}, "x", language="es")
    assert "write the final text in German" in fixed and "NEVER translate" not in fixed


# --------------------------------------------------------------------------- classification

CLASSIFY = [
    ("¿Cuál es la capital de Australia?", False, "answer"), ("Hazlo más formal", True, "edit"),
    ("Escribe un correo a Juan diciendo que llego tarde", False, "write"),
    ("Por favor, ¿puedes hacerlo más corto?", True, "edit"),
    ("Quelle est la capitale de l'Australie ?", False, "answer"), ("Rends ça plus formel", True, "edit"),
    ("Écris un mail à Paul pour dire que je suis en retard", False, "write"),
    ("Was ist die Hauptstadt von Australien?", False, "answer"), ("Mach das förmlicher", True, "edit"),
    ("Kannst du das bitte kürzen", True, "edit"), ("Schreib eine E-Mail an Anna, dass ich später komme", False, "write"),
    ("Jaka jest stolica Australii?", False, "answer"), ("Popraw ten tekst", True, "edit"),
    ("Napisz maila do Anny, że się spóźnię", False, "write"),
    ("Mi Ausztrália fővárosa?", False, "answer"), ("Tedd formálisabbá", True, "edit"),
    ("Írj egy e-mailt Péternek, hogy késni fogok", False, "write"),
    ("Care este capitala Australiei?", False, "answer"), ("Fă-l mai formal", True, "edit"),
    ("Scrie un email lui Ion că întârzii", False, "write"),
    ("Какая столица Австралии?", False, "answer"), ("Сделай это более формальным", True, "edit"),
    ("Напиши письмо Ивану, что я опаздываю", False, "write"),
    ("Яка столиця Австралії?", False, "answer"), ("Зроби це більш формальним", True, "edit"),
    ("Напиши листа Івану, що я запізнюся", False, "write"),
    ("澳大利亚的首都是哪里？", False, "answer"), ("把这个改得正式一点", True, "edit"), ("写一封邮件给老王", False, "write"),
    ("ऑस्ट्रेलिया की राजधानी क्या है?", False, "answer"), ("इसे औपचारिक बना दो", True, "edit"),
    ("राहुल को ईमेल लिख दो", False, "write"),
    ("ఆస్ట్రేలియా రాజధాని ఏమిటి?", False, "answer"), ("దీన్ని ఫార్మల్‌గా మార్చు", True, "edit"),
    ("రవికి ఒక ఇమెయిల్ రాయి", False, "write"), ("ఇది ఎలా పని చేస్తుంది", False, "answer"),
    ("ஆஸ்திரேலியாவின் தலைநகரம் எது?", False, "answer"), ("இதை formal-ஆ மாத்து", True, "edit"),
    ("ரவிக்கு ஒரு மெயில் எழுது", False, "write"), ("இது எப்படி வேலை செய்யும்", False, "answer"),
    ("isko formal bana do", True, "edit"), ("Rahul ko email likh do", False, "write"),
    ("Australia ki capital kya hai", False, "answer"), ("idi ela pani chestundi", False, "answer"),
    ("Сделай это более формальным", False, "write"),              # edit verb without a selection -> write
]


@pytest.mark.parametrize("text,sel,want", CLASSIFY)
def test_classify_other_languages(text, sel, want):
    assert assistant.heuristic_classify(text, sel, "notepad.exe | Untitled") == want


def test_classify_other_language_unclear_goes_to_model():
    assert assistant.heuristic_classify("Привіт, Парад, мені цікаво", False, "notepad.exe | x") is None

    class FakeAI:
        def chat(self, model, system, user, max_tokens, timeout):
            return "answer"
    assert assistant.classify_command("Привіт, мені цікаво", False, "notepad.exe | x", ai=FakeAI(), model="m") == \
        "answer"


def test_classify_english_unchanged():
    assert assistant.heuristic_classify("what's the capital of France", False) == "answer"
    assert assistant.heuristic_classify("make this more formal", True) == "edit"
    assert assistant.heuristic_classify("write a reply saying yes", False) == "write"


def test_needs_selection_other_languages():
    for q in ["Resume esta página", "Résume cette page", "Fasse diese Seite zusammen", "Streść tę stronę",
              "Foglald össze ezt az oldalt", "Rezumă pagina asta", "Перескажи эту страницу",
              "Перекажи цю сторінку", "总结一下这个页面", "इस पेज का सारांश बताओ", "ఈ పేజీని సంక్షిప్తంగా చెప్పు",
              "இந்தப் பக்கத்தை சுருக்கமாக சொல்"]:
        assert assistant.needs_selection(q), q
    assert not assistant.needs_selection("¿Cuál es la capital de Australia?")


def test_answer_prompt_asks_for_question_language():
    p = answer_system_prompt("Notepad", "")
    assert "SAME language as the user's question" in p


# --------------------------------------------------------------------------- voice actions

ACTIONS = {
    "send": ["¡Envíalo!", "Envoie.", "Senden.", "Schick es ab!", "Wyślij.", "Küldd el!", "Trimite.", "Trimite-l.",
             "Trimite mesajul.", "Отправь.", "Надішли.", "Відправ!", "发送。", "發送", "भेजो।", "Bhejo.",
             "Send kar do.", "Äh, senden", "Yyy, wyślij", "పంపు.", "పంపించు", "సెండ్ చెయ్యి", "send చెయ్యి",
             "அனுப்பு.", "அனுப்புங்க", "send பண்ணு", "Send pannu"],
    "newline": ["Nueva línea.", "À la ligne", "Neue Zeile.", "Nowa linia", "Új sor.", "Rând nou.", "Новая строка",
                "Новий рядок", "换行", "नई लाइन", "కొత్త లైన్", "புது லைன்"],
    "undo": ["Deshacer", "Annule", "Mach das rückgängig", "Cofnij.", "Visszavonás", "Anulează", "Отмени", "Скасуй",
             "撤销", "अनडू करो", "undo చెయ్యి", "undo பண்ணு"],
    "undo_last": ["Borra eso.", "Efface ça !", "Lösch das.", "Usuń to.", "Töröld.", "Șterge asta.", "Удали это.",
                  "Видали це", "删掉", "मिटा दो", "తీసేయ్", "డిలీట్ చెయ్యి", "அதை நீக்கு", "delete பண்ணு"],
    "select_all": ["Selecciona todo, por favor.", "Sélectionne tout", "Alles auswählen, bitte.", "Zaznacz wszystko",
                   "Jelölj ki mindent", "Selectează tot.", "Выдели всё.", "Виділи все", "全選", "सब सेलेक्ट करो",
                   "sab select karo", "అన్నీ సెలెక్ట్ చెయ్యి", "எல்லாம் செலக்ட் பண்ணு"],
    "cancel": ["Olvídalo.", "Laisse tomber", "Vergiss es.", "Nieważne.", "Mindegy.", "Nu contează.", "Неважно",
               "Неважливо", "算了", "रहने दो", "Rehne do.", "వద్దు", "వదిలేయ్", "வேண்டாம்", "கேன்சல் பண்ணு"],
}


@pytest.mark.parametrize("name,text", [(n, t) for n, ts in ACTIONS.items() for t in ts])
def test_actions_other_languages(name, text):
    a = actions.parse_action(text)
    assert a is not None and a.name == name, text


@pytest.mark.parametrize("text", [
    "Envíalo a Juan mañana", "Por favor envía el informe", "Senden Sie mir bitte den Bericht",
    "Wyślij raport do Anny", "Küldd el a jelentést Péternek", "Trimite raportul mâine", "Надішли звіт завтра",
    "Отправь это Ивану завтра", "发送给他", "Egal was passiert, ich komme", "Mindegy, holnap megyek",
    "राहुल को भेजो कल", "أرسل", "Borra eso de la lista mañana", "రిపోర్ట్ రవికి పంపు", "வேண்டாம் என்று சொன்னார்",
    "report bhejo Rahul ko kal"])
def test_actions_never_hijack_dictation(text):
    assert actions.parse_action(text) is None


def test_action_english_unchanged():
    assert actions.parse_action("Send it!").name == "send"
    assert actions.parse_action("send please") is None
    assert actions.normalize("New-line.") == "new line"


# --------------------------------------------------------------------------- read aloud
from parrot.backend.platform.base import Platform, SystemVoice  # noqa: E402
from parrot.backend.voice.tts.speaker import Speaker  # noqa: E402

EN = SystemVoice(id="en-zira", name="Zira", language="en", quality=10)
DE = SystemVoice(id="de-katja", name="Katja", language="de", quality=10)


class _Plat(Platform):
    def __init__(self, voices):
        self.voices = voices
        self.spoken = []

    def system_voices(self):
        return list(self.voices)

    def synthesize(self, text, voice_id=None, rate=1.0):
        self.spoken.append((text, voice_id))
        return np.full(2400, 3000, np.int16), 24000


class _Router:
    def __init__(self, tts=True):
        self.tts, self.said = tts, []

    def can(self, job):
        return self.tts

    def speak(self, text, voice=None, speed=1.0, timeout=30):
        self.said.append(text)
        import io
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(np.full(2400, 3000, np.int16).tobytes())
        return buf.getvalue(), "audio/wav"


def _speaker(voices, router, settings=None):
    sp = Speaker(_Plat(voices), router, settings or {"voice_engine": "system"})
    sp._out = _Out()
    return sp


def test_voice_routing():
    sp = _speaker([EN], _Router())
    assert sp._choose("Hello there.") == ("system", "en-zira")
    assert sp._choose("今天天气很好。") == ("cloud", None)                  # nothing local speaks Chinese
    sp = _speaker([EN, DE], _Router())
    assert sp._choose("Die Hauptstadt ist Canberra.") == ("system", "de-katja")
    assert _speaker([EN], _Router(tts=False))._choose("Столица Австралии — Канберра.") == ("none", None)
    assert _speaker([EN], _Router(), {"voice_engine": "cloud"})._choose("Hello") == ("cloud", None)
    off = {"voice_engine": "system", "auto_voice_language": False}
    assert _speaker([EN], _Router(), off)._choose("Столица Австралии — Канберра.") == ("none", None)


def test_the_built_in_voice_can_be_switched_off():
    off = {"voice_engine": "system", "offline_voice": False}
    assert _speaker([EN], _Router(), off)._choose("Hello there.") == ("cloud", None)     # never the system voice
    assert _speaker([EN], _Router(tts=False), off)._choose("Hello there.") == ("none", None)   # quiet, not weird
    assert _speaker([EN], _Router(), {"voice_engine": "system"})._choose("Hello there.") == ("system", "en-zira")


class _BrokenRouter(_Router):
    def speak(self, text, voice=None, speed=1.0, timeout=30):
        raise RuntimeError("gateway down")


def test_a_failing_cloud_voice_is_reported_and_never_replaced_by_the_built_in_voice():
    from parrot.backend.ai import AIError

    class Retired(_Router):
        def speak(self, text, voice=None, speed=1.0, timeout=30):
            raise AIError("OpenAI doesn't offer gpt-4o-mini-tts (or it was retired).", provider="openai")

        def describe(self, job):
            return "OpenAI · gpt-4o-mini-tts"
    for router, model, reason in (
            (Retired(), "OpenAI · gpt-4o-mini-tts", "OpenAI doesn't offer gpt-4o-mini-tts (or it was retired)."),
            (_BrokenRouter(), "the cloud voice", "The voice service could not be reached.")):
        for built_in_allowed in (True, False):
            sp = _speaker([EN], router, {"voice_engine": "cloud", "offline_voice": built_in_allowed})
            told, done = [], threading.Event()
            sp.on_problem = lambda model, why, told=told: told.append((model, why))
            sp.speak("Hello there. This is the second sentence.", on_done=done.set)
            assert done.wait(5)
            assert sp.platform.spoken == []                       # no other voice steps in
            assert told == [(model, reason)]                      # told once, with the voice model named


def test_the_user_is_told_which_voice_model_has_the_problem(ctrl):
    ctrl.speaker().on_problem("OpenAI · gpt-4o-mini-tts", "OpenAI doesn't offer gpt-4o-mini-tts (or it was retired).")
    state, title, sub = ctrl.ui.shown("error")[-1][1:4]
    assert title == "Couldn't read this aloud"
    assert "OpenAI · gpt-4o-mini-tts" in sub and "retired" in sub and "Settings" in sub


def test_the_user_is_told_which_voice_is_reading_when_another_one_steps_in(ctrl):
    from parrot.backend.ai import AIError
    from parrot.backend.ai.router import Route
    error = AIError("OpenAI doesn't offer gpt-4o-mini-tts (or it was retired).", provider="openai")
    for _ in range(2):                                           # said once, not for every sentence
        ctrl._provider_stepped_in("tts", Route("openai", "gpt-4o-mini-tts"), error,
                                  Route("gemini", "gemini-3.1-flash-preview-tts"))
    notes = [e for e in ctrl.ui.events if e[0] == "notify"]
    assert len(notes) == 1
    title, body = notes[0][1:3]
    assert title == "Voice is now via Google Gemini"
    assert "OpenAI's voice has a problem" in body and "Settings, Voice" in body


def test_voice_routing_romanized_hinglish_uses_an_english_voice_without_cloud():
    assert _speaker([EN], _Router(tts=False))._choose("Meeting kal 4 baje hai, sabko bata do.") == ("system", "en-zira")


# --------------------------------------------------------------------------- code-switching (rules)

def test_code_switching_default_romanizes_hindi_telugu_tamil(tmp_path):
    from parrot.backend.core import rules
    r = rules.AppRules(tmp_path / "rules.json")
    assert r.code_switching_mode == "default" and r.code_switching == "romanized"
    for code in ("hi", "te", "ta"):
        assert r.romanize(code) and ROMANIZED_INSTRUCTION in r.prompt_addendum(AppContext(process="notepad.exe"), language=code)
    for code in ("ru", "zh", "de", None):
        assert not r.romanize(code) and r.prompt_addendum(AppContext(process="notepad.exe"), language=code) == ""
    r.code_switching = "native"
    assert r.code_switching_mode == "native" and r.prompt_addendum(AppContext(process="notepad.exe"), language="hi") == ""
    assert rules.AppRules(tmp_path / "rules.json").code_switching_mode == "native"         # persisted
    r.code_switching = "romanized"
    assert r.prompt_addendum(AppContext(process="notepad.exe"), language="ru") == ROMANIZED_INSTRUCTION  # explicit: always
    text = ROMANIZED_INSTRUCTION
    assert all(w in text for w in ("Hinglish", "Tenglish", "Tanglish", "Latin script", "English words stay English"))


def test_old_rules_file_without_explicit_flag_is_default(tmp_path):
    from parrot.backend.core import rules
    p = tmp_path / "rules.json"
    p.write_text('{"apps": {}, "code_switching": "native"}', encoding="utf-8")
    assert rules.AppRules(p).code_switching_mode == "default"


def test_speaker_skips_language_it_cannot_speak():
    sp = _speaker([EN], _Router(tts=False))
    done = threading.Event()
    sp.speak("澳大利亚的首都是堪培拉。", on_done=done.set)
    assert done.wait(5)
    assert sp.last_engine == "none" and sp.platform.spoken == []


class _Out:
    class _S:
        latency = 0.0

        def __init__(self):
            self.n = 0

        def write(self, b):
            self.n += 1

    def __init__(self):
        self.stream, self.lock = self._S(), threading.RLock()

    def acquire(self):
        return self.stream

    def release(self, broken=False):
        pass

    def close(self):
        pass


def test_speaker_switches_to_cloud_for_other_language():
    router = _Router()
    sp = _speaker([EN], router)
    done = threading.Event()
    sp.speak("Die Hauptstadt von Australien ist Canberra.", on_done=done.set)
    assert done.wait(5)
    assert sp.last_engine == "cloud" and router.said and sp._out.stream.n > 0


def test_speaker_uses_the_system_voice_and_reports_levels():
    sp = _speaker([EN], _Router(tts=False))
    levels, done = [], threading.Event()
    sp.speak("Hello there. This is Parrot.", on_level=levels.append, on_done=done.set)
    assert done.wait(5)
    assert sp.platform.spoken and levels and levels[-1] == 0.0       # the beak always closes


def test_speakable_localised():
    assert voice.speakable("- 第一点\n- 第二点") == "第一点。第二点。"
    assert voice.speakable("**Hola** amigos & familia\n- uno\n- dos") == "Hola amigos y familia. uno. dos."
    assert voice.speakable("Das steht auf https://x.com") == "Das steht auf ein Link."
    long = "Das ist ein Satz über Berlin. " * 60
    out = voice.speakable(long, max_chars=200)
    assert out.endswith("Mehr steht auf dem Bildschirm.") and len(out) <= 200
    assert voice.speakable("e.g. this works") == "for example, this works."         # English unchanged


def test_chunking_splits_cjk_and_danda():
    assert voice.split_chunks("第一句。第二句！第三句？")[0] == "第一句。"
    assert len(tts_cloud.chunk_text("यह पहला वाक्य है और यह काफी लंबा वाक्य है। " * 12)) > 1


def test_any_indian_script_is_written_in_english_letters_whoever_recognised_it(ctrl):
    """Seen live on 5 Dec: one recogniser wrote Kannada and Gujarati speech in English letters and another
    in their own script, and the second was typed as it came: the rule knew only Hindi, Telugu and Tamil."""
    from parrot.apps import AppContext
    from parrot.backend.core import lang
    from parrot.backend.prompts.dictation import ROMANIZED_INSTRUCTION
    kannada, gujarati = "ಸರ್ ಚೆನ್ನಾಗಿದಿಯಾ, ಏನ್ ಮಾಡ್ತಾಯಿರಿ.", "કેમ છો કાકા? મજામાં."
    assert lang.script_of(kannada) == "Kannada" and lang.script_of(gujarati) == "Gujarati"
    assert lang.has_indic("Good morning, sir. ಚೆನ್ನಾಗಿ ದಿಯಾ") and not lang.has_indic("Good morning sir, kem cho?")
    ctrl.settings.set("spoken_languages", ["en", "te", "hi"])
    notes = AppContext(process="notes", bundle_id="com.apple.Notes")
    for said_text in (kannada, gujarati, "Good morning, sir. ಚೆನ್ನಾಗಿ ದಿಯಾ ಏಮ್ ಚೇಸ್ತುನ್ನಾರಿ, ಊಟ ಆಯ್ಂದಾ?"):
        plan = ctrl._plan_dictation(said_text, notes, None, [])
        assert plan["needs_ai"] and plan["quick"] is None             # never typed as it came
        assert ROMANIZED_INSTRUCTION in plan["system"]
    assert "Kannada" in ROMANIZED_INSTRUCTION and "any other Indian script" in ROMANIZED_INSTRUCTION
    assert "any other Indian script" in ctrl._stt_hint(notes)          # the recogniser is asked too

    class Seg:
        def __init__(self, text):
            self.text = text
    assert ctrl._off_language([Seg(kannada)])                         # and asked again when it did not listen
    ctrl.settings.set("spoken_languages", ["en", "hi"])               # one Indian language chosen: Kannada is
    assert lang.resolve(kannada, ctrl.settings) is None               # still not taken for misheard Hindi
    ctrl.rules.code_switching = "native"                              # the user wants the real scripts
    plan = ctrl._plan_dictation(kannada, notes, None, [])
    assert not plan["system"] or ROMANIZED_INSTRUCTION not in plan["system"]
    assert not ctrl._off_language([Seg(kannada)])


def test_a_model_that_leaves_the_script_is_asked_once_more_for_latin_letters(ctrl, monkeypatch):
    """Seen live on 5 Dec: one of two identical requests came back in Malayalam script."""
    asked = []

    def chat(job, system, user, **_kw):
        asked.append(system)
        return "Njan nale officil varam."
    monkeypatch.setattr(ctrl.router, "chat", chat)
    malayalam = "ഞാൻ നാളെ ഓഫീസിൽ വരാം"
    assert ctrl._in_latin_letters(malayalam, malayalam) == "Njan nale officil varam."
    assert len(asked) == 1 and "Do not translate" in asked[0]
    assert ctrl._in_latin_letters("Njan nale varam.", malayalam) == "Njan nale varam." and len(asked) == 1
    monkeypatch.setattr(ctrl.router, "chat", lambda *a, **k: malayalam)       # still in the script: keep the first
    assert ctrl._in_latin_letters(malayalam, malayalam) == malayalam
    ctrl.rules.code_switching = "native"                                      # the user wants the script
    monkeypatch.setattr(ctrl.router, "chat", chat)
    assert ctrl._in_latin_letters(malayalam, malayalam) == malayalam and len(asked) == 1


def test_a_recogniser_that_ignores_the_script_request_is_not_asked_twice_for_ever(ctrl):
    """Seen live on 5 Dec with OpenAI: 11 of 11 dictations were recognised twice and came back in the same
    script, 1 to 3.5 s later each; the clean-up wrote them in English letters either way."""
    class Seg:
        def __init__(self, text):
            self.text = text
    ctrl.settings.set("spoken_languages", ["en", "te", "hi"])
    telugu, tamil = [Seg("ఏం సార్ ఎన్ని సార్లు ఫోన్ చేయాలి")], [Seg("என்ன சார், என்ன பண்றீங்க?")]
    assert ctrl._off_language(telugu) == "script" and ctrl._off_language(tamil) == "script"
    ctrl._script_again_failed = 2                                   # asked twice, the script came back twice
    assert ctrl._off_language(telugu) == "" and ctrl._off_language(tamil) == ""
    pieces = [Seg("काय सर, काय झालं?"), Seg("सकाली."), Seg("तुमी.")]
    assert ctrl._off_language(pieces) == "script"                   # several phrases: one clip mends cut words
    assert ctrl._off_language([Seg("встреча завтра в три")]) == "language"      # really another language
    assert ctrl._off_language([Seg("Good morning sir, kem cho?")]) == ""
