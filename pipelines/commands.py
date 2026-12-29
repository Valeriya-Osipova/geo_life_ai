"""Conservative Russian shortcuts and checks for automatic profile changes."""
import re
from .assistant_tools import TERRITORIES, CRITERIA, Answer, Edit, Patch

ALIASES={
    "entrance":r"метро", "park":r"парк(?!овк)", "football":r"футбол",
    "mall":r"\b(?:тц|трк|трц)\b|торгов\w*(?:[- ]развлекательн\w*)?\s+центр",
    "parking":r"парковк", "grocery":r"продукт|магазин", "stop":r"останов",
    "food":r"кафе|ресторан", "pharmacy":r"аптек", "health":r"медицин|поликлиник",
    "fitness":r"фитнес|спорт", "kindergarten":r"детск\w* сад|детсад", "school":r"школ",
    "green":r"зел[её]н|растительн", "built":r"застрой", "water":r"вод[аыеу]", "road":r"дорог|трасс",
    "industry":r"промзон|промышлен", "housing":r"жил\w* (?:дом|здан)|плотност",
}


def clarify(question):
    return Answer(intent="clarify",features=[],question=question,guidance=None)


def territory(text):
    if text in ("весь регион","везде","по всему региону"):
        return "all"
    if text in ("всему петербургу","петербурге","петербург","всему санкт-петербургу","санкт-петербурге","спб"):
        return "spb"
    if text in ("кудрово и мурино","мурино и кудрово"):
        return "suburbs"
    for key,name in TERRITORIES.items():
        name=name.casefold()
        if text in (name,re.sub(r"(ий|ый) район$", "ом районе", name),name.removesuffix(" район")):
            return key


START=r"(?:(?:я )?хочу жить|ищу жиль[её]|(?:подбери|найди)(?: мне)? (?:место|район|жиль[её])|новый поиск)"
NEAR=r"(?:рядом с|с хорошей доступностью|недалеко от|около)"
SUBJECTS={
    "entrance":r"метро", "park":r"парк(?:ом|а|и|ов|ами)?",
    "football":r"футбольн\w* (?:пол\w*|площад\w*)",
    "mall":r"(?:тц|трк|трц|торгов\w*(?:[- ]развлекательн\w*)?\s+центр\w*)",
    "grocery":r"(?:продуктов\w* )?магазин\w*", "school":r"школ\w*",
    "health":r"поликлиник\w*|медицин\w*", "pharmacy":r"аптек\w*",
}
CHOICE="Начать новый поиск или добавить к текущему?"


def subject(text):
    return next((k for k,pattern in SUBJECTS.items() if re.fullmatch(pattern,text)),None)


def search_intent(message):
    text=" ".join(message.casefold().replace("ё","е").strip(" .!").split())
    # A territory-only command moves an existing search. A description with
    # criteria starts over, unless the user explicitly asks for an amendment.
    if re.search(r"\b(?:добавь|оставь|сохрани|также|еще|убери|измени|сделай)\b",text):
        return "update_profile"
    if re.match(START+r"\b",text) and not text.endswith("?") and (
        text.startswith("новый поиск") or any(re.search(p,text) for p in ALIASES.values())
    ):
        return "replace_profile"
    return "update_profile"


def command(turn):
    """Match the whole utterance. Do not ignore trailing modifiers or negations."""
    t=" ".join(turn.message.casefold().replace("ё","е").strip(" .!").split())
    if t in ("не хочу жить в центре","не в центре","без центра"):
        return clarify("Исключить именно Центральный район Санкт-Петербурга?")
    if t in ("да","да, исключи") and turn.history and turn.history[-1].endswith("Исключить именно Центральный район Санкт-Петербурга?"):
        if turn.profile.district or turn.profile.polygon or "spb" not in turn.profile.areas:
            return clarify("Перейти к поиску по Петербургу без Центрального района?")
        return Patch(area="outer",fresh=False,edits=[])
    if t in ("хочу жить в центре","в центре","центр"):
        return clarify("Вы имеете в виду Центральный район Санкт-Петербурга?")
    area=None
    edits=[]
    active={CRITERIA[r.feature]["family"]:r for r in turn.profile.rules if r.enabled}
    def add(family,weight=None,maximum=None,remove=False):
        old=active.get(family)
        feature=old.feature if old and maximum is None else family+"_min"
        edits.append(Edit(feature=feature,remove=remove,weight=weight,minimum=None,maximum=maximum,
                          curve=None,params=None,clear_bounds=False))
    description=re.fullmatch(START+r"(?: в (.+?))? "+NEAR+r" (.+)",t)
    if description:
        place,words=description.groups()
        area=territory(place) if place else None
        if place and not area:
            return clarify("В каком городе или районе искать?")
        for word in re.split(r"\s+и\s+|,\s*",words):
            family=subject(word)
            if not family:
                return None
            add(family)
        return Patch(area=area,edits=edits,fresh=True)
    change=re.fullmatch(r"(?:оставь все остальное,? но )?(?:измени|смени) район на (.+)",t)
    if change:
        area=territory(change[1])
        return Patch(area=area,fresh=False,edits=[]) if area else clarify("Какой район выбрать?")
    edit=re.fullmatch(r"(?:(?:а )?еще )?(добавь|учти|убери|отключи|сделай) (.+?)( важнее| менее важн\w*)?",t)
    if edit and (family:=subject(edit[2])):
        op,_,modifier=edit.groups()
        old=active.get(family)
        if op in ("убери","отключи") and not modifier:
            if not old:
                return clarify("Этот критерий уже отключён. Что изменить?")
            add(family,remove=True)
        elif op=="сделай" and modifier:
            delta=1 if modifier==" важнее" else -1
            if delta<0 and (not old or old.weight<=1):
                return clarify("Убрать критерий из оценки?")
            add(family,weight=min(5,int(old.weight if old else 3)+delta))
        elif op in ("добавь","учти") and not modifier:
            add(family)
        else:
            return None
        return Patch(area=None,edits=edits,fresh=False)
    if subject(t) and turn.profile.active:
        return clarify(CHOICE)
    match=re.fullmatch(r"(?:теперь )?(?:(?:хочу жить|ищу жиль[её]|покажи подходящие места|ищи|верни поиск|рассматриваю|выбери) )?(?:только )?(?:в |по )?(.+?)(?: рядом с (.+))?",t)
    if not match:
        return None
    place,near=match.groups()
    area=territory(place)
    if area and near:
        for word in re.split(r"\s+и\s+|,\s*",near):
            if word in ("парком","парками"):
                add("park")
            elif word in ("футбольным полем","футбольной площадкой"):
                add("football")
            elif re.fullmatch(ALIASES["mall"]+r"\w*",word):
                add("mall")
            else:
                return None
    if not area:
        metro=re.fullmatch(r"до метро (?:не больше|не более|максимум) (\d{1,3}) мин(?:ут[ыа]?)?",t)
        if metro:
            add("entrance",maximum=int(metro[1]))
        else:
            return None
    return Patch(area=area,edits=edits,fresh=False)


def permitted(turn,patch):
    """Reject model edits outside the user's stated subjects."""
    text=turn.message.casefold()
    replacing=search_intent(text)=="replace_profile"
    if patch.fresh!=replacing or not (patch.area or patch.edits):
        return False
    if replacing and (not patch.edits or any(e.remove or e.clear_bounds for e in patch.edits)):
        return False
    if patch.area:
        name=TERRITORIES[patch.area].casefold()
        if patch.area=="suburbs":
            if not ("мурино" in text and "кудрово" in text):
                return False
        elif patch.area=="outer" or not any(w in text for w in (
                ["петербург","спб"] if patch.area=="spb" else ["весь регион","всему региону"] if patch.area=="all"
                else [name.split()[0].removesuffix("ий").removesuffix("ый")])):
            return False
        if re.search(r"\b(?:не|кроме|или|исключи)\b",text):
            return False
    for edit in patch.edits:
        if edit.feature not in CRITERIA:
            return False
        family=CRITERIA[edit.feature]["family"]
        if not re.search(ALIASES[family],text):
            return False
        if edit.remove and not re.search("убери|удали|отключи|не (?:нуж|важ)",text):
            return False
        if edit.minimum is not None or edit.maximum is not None:
            if not re.search(r"обязат|строго|не бол|не мен|максимум|минимум",text):
                return False
            if any(v is not None and f"{v:g}" not in re.findall(r"\d+(?:\.\d+)?",text) for v in (edit.minimum,edit.maximum)):
                return False
    return True


def explanation(previous,patch,summary):
    notes=[]
    if patch.area:
        notes.append("Область поиска — "+TERRITORIES[patch.area])
    if patch.edits:
        changes=[]
        for e in patch.edits:
            metric=CRITERIA[e.feature]
            label=metric["label"].lower()
            old=next((r for r in previous.active if r.feature==e.feature),None)
            if old and e.weight is not None and e.weight<old.weight:
                label+=" (меньший приоритет)"
            if e.maximum is not None:
                label+=f" ≤ {e.maximum:g} "+metric["unit"]
            if e.minimum is not None:
                label+=f" ≥ {e.minimum:g} "+metric["unit"]
            changes.append(("убран критерий «"+label+"»") if e.remove else label)
        notes.append("Обновил подбор по условиям — "+", ".join(changes))
    n=summary["ranked"]
    notes.append(f"В рейтинге {n} из {summary['total']} участков" if n else
                 "Проверьте обязательные условия" if summary["statuses"].get("rejected") else
                 "Нет мест с достаточными данными для оценки")
    return ". ".join(notes)+"."
