"""Short dialogue turns. No chat persistence or server-side profile mutation."""
import asyncio
import json
import logging
import re
from collections.abc import Awaitable
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .preferences import Contract, AIProvider
from .ai_provider import CALLS, MODEL, LIMIT, Step, OpenAIResponses, enabled, ledger
from .assistant_tools import Answer, Toolbox, TERRITORIES, CRITERIA, compact

from .scoring import Profile
from .commands import CHOICE,command,clarify,permitted,explanation,search_intent,subject
from .assistant_tools import Patch

router=APIRouter(prefix="/api/ai")
Provider=AIProvider[Step,Awaitable[list]]
log=logging.getLogger(__name__)


class Turn(Contract):
    session: str=Field(pattern="^[a-f0-9-]{36}$")
    message: str=Field(min_length=1,max_length=1200)
    profile: Profile
    selected: str | None=Field(default=None,pattern="^[a-f0-9]{15}$")
    history: list[Annotated[str,Field(max_length=350)]]=Field(default_factory=list,max_length=6)
    confirmed: bool=False
    recent_results: bool=False
    automatic: bool=False


def clean(text):
    text=re.sub(r"(?i)sk-\S+|\S+@\S+|\+?\d[\d ()-]{8,}\d|\d{1,3}\.\d{4,}", "[скрыто]", text)
    return re.sub(r"(?i)\b(?:ул\.|улица|проспект|адрес|address)\s+[^;\n]+","[адрес]",text)


def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))


async def interpret(turn,provider,box,step):
    if turn.automatic:
        action=command(turn)
        if isinstance(action,Answer):
            return action
        if action:
            await box.call("propose_preferences_update",action.model_dump_json())
            box.patch=action
            return Answer(intent="proposal",features=[],question=None,guidance=None)
    # Exact requests for a known area need no inference. Mixed requests,
    # questions and negations still go through the full dialogue.
    if not turn.confirmed and not turn.automatic:
        match=re.fullmatch(r"(?:хочу жить в|ищу жиль[её] в|выбери|только)\s+([^.!?]+)[.!]?",
                           turn.message.casefold())
        if match:
            area=next((k for k,name in TERRITORIES.items()
                       if name.casefold()==match[1].strip()),None)
            if area:
                await box.call("propose_preferences_update",encode(dict(area=area,fresh=False,edits=[])))
                return Answer(intent="proposal",features=[],question=None,guidance=None)
    if provider is None:
        raise HTTPException(422,"Команда требует уточнения")
    context=dict(profile_intent=search_intent(turn.message) if turn.automatic else None,
                 territories=TERRITORIES,criteria={k:v["description"] for k,v in CRITERIA.items()},
                 current=compact(turn.profile),selected=bool(turn.selected),
                 recent=[clean(s) for s in turn.history],message=clean(turn.message),confirmed=turn.confirmed)
    if turn.confirmed:
        context["results"]=await box.explanation()
    elif turn.recent_results:
        context["recent_results"]=await box.rank()
    step.items.append(dict(role="user",content=encode(context)))
    for i in range(CALLS):
        step.allow_tools=step.allow_tools and i<min(2,CALLS-1) and step.remaining>1
        output=await provider.interpret(step)
        items=[x for x in output if x["type"]!="reasoning"]
        if len(items)!=1:
            raise ValueError("one result required")
        item=items[0]
        if item["type"]=="message":
            content=item["content"]
            if len(content)!=1 or content[0]["type"]!="output_text":
                raise ValueError("refusal")
            answer=Answer.model_validate_json(content[0]["text"])
            if any(k not in CRITERIA for k in answer.features):
                raise ValueError("feature")
            prose=(answer.guidance or "")+(answer.question or "")
            if len(prose)>400 or re.search(r"[\d#@:/<>]|sk-|www\.|API[_ ]?KEY|парол|секрет|password|ключ\s+API",prose,re.I):
                raise ValueError("unverified guidance")
            if answer.intent=="clarify":
                if not answer.question or not re.fullmatch(r"[^\d#@:/<>\n.?]{2,180}\?",answer.question):
                    raise ValueError("question")
            elif answer.question is not None:
                raise ValueError("unexpected question")
            if answer.intent=="proposal" and box.proposal is None:
                raise ValueError("missing proposal")
            return answer
        if not step.allow_tools or item["type"]!="function_call":
            raise ValueError("tool limit")
        if turn.automatic and item["name"]=="propose_preferences_update":
            box.patch=Patch.model_validate_json(item["arguments"])
            if not permitted(turn,box.patch):
                return clarify("Какие именно критерии или область поиска нужно изменить?")
        result=await box.call(item["name"],item["arguments"])
        if box.proposal is not None:
            # The validated diff is sufficient. Never let a second completion
            # misrepresent it as already applied or discard it.
            return Answer(intent="proposal",features=[],question=None,guidance=None)
        step.items.extend(output)
        step.items.append(dict(type="function_call_output",call_id=item["call_id"],output=encode(result)))
        if box.focus or box.detail or item["name"] in ("calculate_personal_scores","get_top_locations","get_data_quality"):
            step.allow_tools=False
    raise ValueError("call limit")


async def run(turn:Turn,provider:Provider,*,single_call=False):
    if turn.automatic and len(turn.history)>=2 and turn.history[-1]=="Ассистент: "+CHOICE:
        word=turn.history[-2].removeprefix("Пользователь: ").casefold().strip(" .!")
        decision=turn.message.casefold().strip(" .!")
        if subject(word) and decision in ("новый","новый поиск","начать новый поиск","добавь","добавить","к текущему"):
            prefix="Новый поиск рядом с " if "новый" in decision else "Добавь "
            turn=turn.model_copy(update={"message":prefix+word})
    intent=search_intent(turn.message) if turn.automatic else None
    if intent=="replace_profile":
        # Isolate all inputs, including the model's read-only profile tools.
        # Nothing is published until validation and scoring both succeed.
        turn=turn.model_copy(update=dict(profile=Profile(),history=[],selected=None,
                                         recent_results=False,confirmed=False))
    box=Toolbox(turn)
    step=Step([],not turn.confirmed,[],turn.session)
    if single_call:
        step.remaining=min(step.remaining,1)
    try:
        answer=await interpret(turn,provider,box,step)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        # Never log model output, validation inputs or chat messages.
        log.warning("AI response rejected: %s, confirmed=%s",type(exc).__name__,turn.confirmed)
        if turn.automatic and isinstance(exc,ValueError):
            return dict(answer=clarify("Уточните область поиска или одно условие. Что изменить?"),
                        profile=None,relaxed=[],focus=None,summary=None,detail=None)
        if not turn.confirmed or box.summary is None:
            raise
        answer=Answer(intent="explain",features=[],question=None,guidance=None)
    proposal=answer.intent=="proposal"
    applied=False
    if turn.automatic and proposal:
        if box.relaxed:
            proposal=False
            answer=clarify("Это ослабит обязательное условие. Измените его вручную или уточните запрос.")
            box.summary=box.detail=box.focus=None
        else:
            updated=Toolbox(turn.model_copy(update={"profile":box.proposal,"selected":None}))
            await updated.rank()
            box.summary,box.detail=updated.summary,None
            answer.guidance=explanation(turn.profile,box.patch,box.summary)
            applied=True
    if turn.confirmed or answer.intent in ("explain","coverage","tradeoffs","impact"):
        await box.rank()
        if not box.detail and (turn.selected or box.summary["top"]):
            await box.call("get_location_details",encode({"place":"selected" if turn.selected else "first"}))
    usage=dict(input=sum(u.input_tokens for u in step.usage),output=sum(u.output_tokens for u in step.usage),
               cached=sum(u.cached for u in step.usage),usd=sum(u.cost() for u in step.usage),
               session_usd=ledger.sessions.get(turn.session,0))
    show_facts=applied or turn.confirmed or answer.intent in ("explain","coverage","tradeoffs","impact")
    return dict(answer=answer,applied=applied,profile_intent=intent if applied else None,
                profile=box.proposal if proposal else None,relaxed=box.relaxed if proposal else [],
                focus=box.focus if answer.intent not in ("clarify","unsupported") else None,
                summary=box.summary if show_facts else None,detail=box.detail if show_facts else None,usage=usage)


@router.get("/status")
def status():
    return dict(enabled=enabled() and ledger.total<LIMIT,model=MODEL if enabled() else None)


@router.post("/chat")
async def chat(turn:Turn,request:Request):
    if not enabled():
        raise HTTPException(503,"AI выключен")
    if request.headers.get("sec-fetch-site","same-origin")!="same-origin" or request.headers.get("x-lifemap")!="chat":
        raise HTTPException(403,"Неверный источник")
    ledger.start(turn.session)
    async with ledger.lock:
        # A caller may lower the configured cap for a single smoke check.
        provider=None if request.headers.get("x-lifemap-local-only")=="1" else OpenAIResponses()
        task=asyncio.create_task(run(turn,provider,
            single_call=request.headers.get("x-lifemap-max-calls")=="1"))
        try:
            async with asyncio.timeout(45):
                while not task.done():
                    if await request.is_disconnected():
                        raise HTTPException(499,"Запрос отменён")
                    await asyncio.wait([task],timeout=.15)
                return task.result()
        except (httpx.TimeoutException,TimeoutError):
            raise HTTPException(504,"Истекло время ожидания AI") from None
        except httpx.HTTPError:
            raise HTTPException(503,"Нет связи с AI") from None
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            raise HTTPException(502,"Не удалось проверить ответ ассистента") from None
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
