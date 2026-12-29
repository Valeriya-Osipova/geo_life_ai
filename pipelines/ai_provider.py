"""Stateless Responses transport and single-worker cost guard."""
import asyncio
import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import HTTPException
from pydantic import Field, model_validator

from .preferences import Contract
from .assistant_tools import TOOLS, Answer, schema

PROMPT=Path("pipelines/prompts/assistant.v1.txt").read_text(encoding="utf-8")
RATES={"gpt-5.4-mini":(.75,.075,4.50),"gpt-5.4-mini-2026-03-17":(.75,.075,4.50)}
MODEL=os.getenv("LIFEMAP_AI_MODEL","gpt-5.4-mini")


def setting(name,default,maximum,cast=float):
    try:
        value=cast(os.getenv("LIFEMAP_AI_"+name,str(default)))
        return value if 0<value<=maximum else 0
    except ValueError:
        return 0


CALLS=setting("CALLS",3,4,int)
OUTPUT=setting("OUTPUT",800,1600,int)
LIMIT=setting("BUDGET",.25,100)
SESSION_LIMIT=setting("SESSION_LIMIT",.08,100)
ATTEMPT_LIMIT=setting("ATTEMPT_LIMIT",2,1000,int)


def enabled():
    return bool(MODEL in RATES and LIMIT and SESSION_LIMIT and CALLS and OUTPUT>=128
                and os.getenv("LIFEMAP_AI_ENABLED")=="1"
                and os.getenv("LIFEMAP_AI_REGION_APPROVED")=="1"
                and os.getenv("OPENAI_API_KEY"))


class Usage(Contract):
    input_tokens:int=Field(ge=0)
    output_tokens:int=Field(ge=0)
    cached:int=Field(ge=0)

    @model_validator(mode="after")
    def check(self):
        if self.cached>self.input_tokens:
            raise ValueError("invalid usage")
        return self

    def cost(self):
        inp,hit,out=RATES[MODEL]
        return ((self.input_tokens-self.cached)*inp+self.cached*hit+self.output_tokens*out)/1e6


class Ledger:
    def __init__(self,path=None):
        self.path=path
        self.sessions={}
        self.total=0.
        self.attempts=0
        self.previous=None
        if path and path.exists():
            saved=json.loads(path.read_text())
            self.total=saved["reserved_and_used"]
            self.attempts=saved["attempts"]
            self.sessions=saved["sessions"]
            self.previous=saved["previous_usd"]
        self.recent=deque()
        self.lock=asyncio.Lock()

    def start(self,sid):
        now=time.monotonic()
        while self.recent and self.recent[0]<now-60:
            self.recent.popleft()
        if len(self.recent)>=10 or self.lock.locked() or (sid not in self.sessions and len(self.sessions)>=1024):
            raise HTTPException(429,"Повторите запрос позже")
        self.recent.append(now)
        self.sessions.setdefault(sid,0.)

    def charge(self,sid,usd):
        self.total+=usd
        self.sessions[sid]+=usd
        if self.path:
            temp=self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(dict(reserved_and_used=self.total,attempts=self.attempts,
                                            sessions=self.sessions,previous_usd=self.previous)))
            temp.replace(self.path)

    def reserve(self,sid,usd):
        # A previous in-memory balance cannot be reconstructed from access logs.
        # Count all attempts since migration, including retries and past calls.
        if self.path and self.previous is None and self.attempts>=ATTEMPT_LIMIT:
            raise HTTPException(402,"Нужна сверка расходов")
        if self.total+usd+(self.previous or 0)>LIMIT or self.sessions[sid]+usd>SESSION_LIMIT:
            raise HTTPException(402,"Недостаточно бюджета AI")
        self.attempts+=1
        self.charge(sid,usd)


ledger=Ledger(Path("data/ai-usage.json")) if enabled() else Ledger()


@dataclass
class Step:
    items:list
    allow_tools:bool
    usage:list[Usage]
    sid:str
    remaining:int=CALLS


def payload(step):
    return dict(model=MODEL,instructions=PROMPT,input=step.items,store=False,
                max_output_tokens=OUTPUT,parallel_tool_calls=False,
                tools=[dict(type="function",name=k,strict=True,parameters=schema(v))
                       for k,v in TOOLS.items()] if step.allow_tools else [],
                text=dict(format=dict(type="json_schema",name="answer",strict=True,schema=schema(Answer))))


class OpenAIResponses:
    async def interpret(self,text:Step):
        if not enabled():
            raise HTTPException(503,"AI выключен")
        data=payload(text)
        body=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
        # Conservative byte estimate plus framing. Keep reservation on unknown billing.
        reserve=Usage(input_tokens=len(body)+512,output_tokens=OUTPUT,cached=0).cost()
        async with httpx.AsyncClient(timeout=18,follow_redirects=False) as client:
            for attempt in range(2):
                if not text.remaining:
                    break
                ledger.reserve(text.sid,reserve)
                text.remaining-=1
                try:
                    res=await client.post("https://api.openai.com/v1/responses",content=body,
                        headers={"Authorization":"Bearer "+os.environ["OPENAI_API_KEY"],
                                 "Content-Type":"application/json"})
                except (httpx.ConnectError,httpx.ConnectTimeout):
                    ledger.charge(text.sid,-reserve)
                    if not attempt and text.remaining:
                        await asyncio.sleep(.35)
                        continue
                    break
                if res.status_code==429:
                    ledger.charge(text.sid,-reserve)
                    if not attempt and text.remaining:
                        await asyncio.sleep(.5)
                        continue
                if res.status_code!=200:
                    break
                result=res.json()
                u=result["usage"]
                usage=Usage(input_tokens=u["input_tokens"],output_tokens=u["output_tokens"],
                            cached=(u.get("input_tokens_details") or {}).get("cached_tokens",0))
                ledger.charge(text.sid,usage.cost()-reserve)
                logging.getLogger("uvicorn.error").info(
                    "AI model=%s input=%d cached=%d output=%d usd=%.8f session_usd=%.8f",
                    MODEL,usage.input_tokens,usage.cached,usage.output_tokens,usage.cost(),ledger.sessions[text.sid])
                text.usage.append(usage)
                if result["status"]!="completed":
                    break
                return result["output"]
        raise HTTPException(502,"Не удалось получить ответ AI")
