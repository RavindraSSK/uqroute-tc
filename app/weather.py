"""Typed weather questions for the demo, independent of the archived BFCL runs."""

import json
import math
import os
import re
from datetime import datetime, timedelta
from typing import Literal
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

CITY = r"(?:st\.?|saint)\s+louis(?:,?\s+(?:mo|missouri))?"
WEATHER_QUESTION = re.compile(
    rf"(?:what(?:'s| is| will) (?:the )?|show me (?:the )?)?"
    rf"(?:weather forecast|weather|forecast|will it rain|will it snow)(?: be| looks? like)?"
    rf"(?: (?P<before>today|tomorrow))?(?: (?:in|for) {CITY})?"
    rf"(?: (?P<after>today|tomorrow))?[?.!]*",
    re.IGNORECASE,
)
SMALL = "Qwen/Qwen2.5-7B-Instruct"
FALLBACK = "Qwen/Qwen2.5-14B-Instruct-AWQ"


class WeatherQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=280)
    simulate_fault: bool = False
    mode: Literal["sample", "live"] = "sample"

    @field_validator("question")
    @classmethod
    def normalize_question(cls, text: str) -> str:
        text = " ".join(text.replace("’", "'").split())
        if not WEATHER_QUESTION.fullmatch(text):
            raise ValueError("Ask for today's or tomorrow's weather in St. Louis, MO.")
        return text


class ForecastCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: Literal["get_forecast"]
    day: Literal["today", "tomorrow"]

    def display(self) -> str:
        return f'get_forecast(location="St. Louis, MO", day="{self.day}")'


def live_config() -> tuple[str, str, float] | None:
    small_url = os.getenv("UQROUTE_WEATHER_7B_URL")
    fallback_url = os.getenv("UQROUTE_WEATHER_14B_URL")
    try:
        cutoff = float(os.getenv("UQROUTE_WEATHER_CUTOFF", "nan"))
    except ValueError:
        return None
    if small_url and fallback_url and math.isfinite(cutoff) and cutoff >= 0:
        return small_url, fallback_url, cutoff
    return None


def request_json(url: str, *, payload: dict | None = None, timeout: float = 8) -> dict:
    headers = {"Accept": "application/geo+json", "User-Agent": "UQRoute-TC Weather Demo"}
    data = None
    if payload is not None:
        headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        data = json.dumps(payload).encode()
    with urlopen(Request(url, data=data, headers=headers), timeout=timeout) as response:
        return json.load(response)


def forecast(call: ForecastCall) -> str:
    point = request_json("https://api.weather.gov/points/38.6270,-90.1994")
    forecast_url = point["properties"]["forecast"]
    if not forecast_url.startswith("https://api.weather.gov/gridpoints/"):
        raise ValueError("Unexpected forecast source")
    periods = request_json(forecast_url)["properties"]["periods"]
    zone = ZoneInfo("America/Chicago")
    day = datetime.now(zone).date() + timedelta(days=call.day == "tomorrow")
    for period in periods:
        date = datetime.fromisoformat(period["startTime"]).astimezone(zone).date()
        if period["isDaytime"] and date == day:
            return f"St. Louis, MO · {day:%b %d}\n{period['detailedForecast']}"
    raise ValueError("No daytime forecast was returned")


def model_call(
    url: str, model: str, question: str, *, tool_error: str = "", score_retry: bool = False,
) -> tuple[ForecastCall | None, float | None]:
    instruction = (
        'Return only JSON with {"tool":"get_forecast","day":"today" or "tomorrow"}. '
        'The tool only supports St. Louis, MO. Assume tomorrow when no day is given.'
    )
    messages = [{"role": "system", "content": instruction}, {"role": "user", "content": question}]
    if tool_error:
        messages.append({
            "role": "user",
            "content": f"The previous weather tool call failed. Error: {tool_error} Produce a fresh call.",
        })
    response = request_json(url, payload={
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 96,
        "logprobs": score_retry,
    }, timeout=30)
    choice = response["choices"][0]
    if choice.get("finish_reason") == "length":
        return None, None
    content = choice["message"].get("content") or ""
    try:
        call = ForecastCall.model_validate_json(content)
    except ValueError:
        return None, None
    tokens = (choice.get("logprobs") or {}).get("content") or []
    if not tokens or "".join(token["token"] for token in tokens).strip() != content.strip():
        return call, None
    values = [token["logprob"] for token in tokens]
    if any(value is None or not math.isfinite(value) or value > 0 for value in values):
        return call, None
    return call, -sum(values) / len(values)


def run_weather(request: WeatherQuestion, config: tuple[str, str, float] | None) -> dict:
    match = WEATHER_QUESTION.fullmatch(request.question)
    wanted_day = match["before"] or match["after"] or "tomorrow"
    expected = ForecastCall(tool="get_forecast", day=wanted_day.lower())
    steps = [{"title": "Question", "detail": request.question}]
    result = {"mode": request.mode, "steps": steps, "answer": None, "error": None}
    sample = request.mode == "sample"
    small_url, fallback_url, cutoff = ("", "", 0.020) if sample else config

    def add(title: str, detail: str) -> None:
        steps.append({"title": title, "detail": detail})

    def read_forecast(call: ForecastCall) -> str:
        if sample:
            return (
                f"Sample forecast for St. Louis, MO ({call.day}): "
                "partly cloudy, high 52°F, 20% chance of rain. Fictional data."
            )
        return forecast(call)

    source = "Simulated tool response" if sample else "National Weather Service"
    try:
        call, _ = (expected, None) if sample else model_call(small_url, SMALL, request.question)
        add("7B tool call", call.display() if call else "No valid tool call returned.")
        if request.simulate_fault:
            error = "Simulated tool timeout."
        elif call != expected:
            error = "The tool call did not match the requested date or schema."
        else:
            try:
                result["answer"] = read_forecast(call)
                add("Forecast returned", source)
                return result
            except (OSError, ValueError, KeyError, TypeError):
                error = "The forecast service did not return a usable result."
        add("Tool error", error)

        retry, score = (expected, 0.031) if sample else model_call(
            small_url, SMALL, request.question, tool_error=error, score_retry=True,
        )
        add("7B retry", retry.display() if retry else "No valid retry returned.")
        if retry != expected or score is None:
            use_fallback = True
            add("Recovery gate", "Mandatory referral to 14B. The retry is invalid or could not be scored.")
        else:
            use_fallback = score > cutoff
            prefix = "Illustrative score" if sample else "Retry NLL"
            route = "Call 14B" if use_fallback else "Keep 7B"
            add("Recovery gate", f"{prefix} {score:.6g} · Weather cutoff {cutoff:.6g} · {route}")
        if use_fallback:
            retry, _ = (expected, None) if sample else model_call(
                fallback_url, FALLBACK, request.question, tool_error=error,
            )
            add("14B replacement", retry.display() if retry else "No valid replacement returned.")
        if retry != expected:
            result["error"] = "The chosen tool call did not match the weather question."
        else:
            result["answer"] = read_forecast(retry)
            add("Forecast returned", source)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        result["error"] = "The model or forecast service did not return a usable response."
    return result
