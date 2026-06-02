import json
import logging
import re
import uuid
from typing import Any

from openai import AsyncOpenAI
from google import genai

from ..config import settings
from .prompts import SYSTEM_PROMPT, SCRAPING_PROMPT
from .tools import execute_tool, TOOL_REGISTRY
from ..db.postgres import get_pool
from ..models.schemas import AnalysisReport

logger = logging.getLogger(__name__)


class ReActAgent:
    def __init__(self, user_id: str = "default", api_key: str | None = None):
        self.user_id = user_id
        self.request_id = str(uuid.uuid4())[:8]
        self.steps: list[dict] = []
        self.step_count = 0

        self.openai = AsyncOpenAI(
            api_key=api_key or settings.openai_api_key,
        )
        self.google = genai.Client(
            api_key=settings.google_api_key,
        )

    def _tools_description(self) -> str:
        lines = []
        for name, spec in TOOL_REGISTRY.items():
            lines.append(f"- {name}: {spec['description']}")
            lines.append(f"  Input: {json.dumps(spec['input_schema'])}")
        return "\n".join(lines)

    async def _call_llm(self, messages: list[dict]) -> str:
        provider = settings.primary_provider
        last_error = None

        for attempt in range(2):
            try:
                if provider == "openai":
                    resp = await self.openai.chat.completions.create(
                        model=settings.openai_model,
                        messages=messages,
                        temperature=0.1,
                        max_tokens=2000,
                    )
                    return resp.choices[0].message.content or ""
                else:
                    resp = await self.google.aio.models.generate_content(
                        model=settings.google_model,
                        contents=messages[-1]["content"],
                        config=genai.types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            max_output_tokens=2000,
                        ),
                    )
                    return resp.text or ""
            except Exception as e:
                last_error = e
                logger.warning(f"Provider {provider} failed: {e}")
                if attempt == 0:
                    provider = "google" if provider == "openai" else "openai"
                    logger.info(f"Falling back to {provider}")

        raise last_error or RuntimeError("All providers failed")

    async def _parse_action(self, text: str) -> tuple[str, dict]:
        text = text.strip()
        import re

        logger.debug("=== _parse_action input ===")
        logger.debug(repr(text[:500]))

        brace_depth = 0
        start = -1
        candidates = []
        for i, ch in enumerate(text):
            if ch == '{':
                if brace_depth == 0:
                    start = i
                brace_depth += 1
            elif ch == '}':
                brace_depth -= 1
                if brace_depth == 0 and start >= 0:
                    candidates.append(text[start:i + 1])
                    start = -1

        logger.debug(f"Found {len(candidates)} brace-balanced candidates")
        for idx, c in enumerate(candidates):
            logger.debug(f"  candidate {idx}: has action={'"action"' in c}, first 80={repr(c[:80])}")

        for candidate in candidates:
            if '"action"' in candidate:
                try:
                    data = json.loads(candidate)
                    action = data.get("action", "final_report")
                    action_input = data.get("action_input", {})
                    logger.debug(f"Parsed: action={action}, input={action_input}")
                    return action, action_input
                except json.JSONDecodeError as e:
                    logger.debug(f"  JSON parse failed: {e}")
                    continue

        try:
            data = json.loads(text)
            logger.debug("Parsed full text as JSON")
        except json.JSONDecodeError:
            logger.debug("Full text not valid JSON, returning summary fallback")
            return "final_report", {
                "summary": text[:2000],
                "company_name": "Unknown",
            }

        action = data.get("action", "final_report")
        action_input = data.get("action_input", {})
        return action, action_input

    def _detect_language(self, text: str, url: str = "", company_name: str = "") -> str:
        french_url_patterns = [
            ".fr/", "/fr/", "fr.wikipedia", "lemonde", "lefigaro",
            "liberation", ".be/", ".ch/", "afrique", "africa",
        ]
        url_lower = url.lower()
        if any(p in url_lower for p in french_url_patterns):
            return "french"
        combined = f"{text[:500]} {company_name} {url_lower}"
        french_chars = len(re.findall(r'[éèêëàâùûüôîïçÉÈÊËÀÂÙÛÜÔÎÏÇ]', combined))
        if french_chars > 2:
            return "french"
        french_words = len(re.findall(r'\b(le|la|les|des|pour|avec|dans|sur|est|sont|une|cette|leur|site|afrique)\b', combined, re.IGNORECASE))
        if french_words > 3:
            return "french"
        return "english"

    async def _extract_company_from_scrape(self, raw_text: str) -> dict:
        messages = [
            {"role": "system", "content": SCRAPING_PROMPT},
            {"role": "user", "content": f"Webpage content:\n{raw_text[:4000]}"},
        ]
        text = await self._call_llm(messages)
        try:
            return json.loads(text.strip().strip("`").strip())
        except json.JSONDecodeError:
            return {"company_name": "Unknown"}

    async def run(self, url: str, scraped_content: str, known_name: str | None = None) -> AnalysisReport:
        if known_name:
            company_name = known_name
            extracted = {"company_name": known_name}
        else:
            extracted = await self._extract_company_from_scrape(scraped_content)
            company_name = extracted.get("company_name", "Unknown")

        pool = get_pool()
        row = await pool.fetchrow(
            "SELECT cache_data FROM competitor_cache WHERE url = $1",
            url,
        )
        if row and row["cache_data"]:
            logger.info(f"Cache hit for {url}")
            cached = json.loads(row["cache_data"]) if isinstance(row["cache_data"], str) else row["cache_data"]
            return AnalysisReport(**cached)

        language = self._detect_language(scraped_content, url, company_name)

        lang_instruction = "Write the ENTIRE analysis in French (résumé, forces, faiblesses, recommandations — tout en français)." if language == "french" else "Write the analysis in English."

        context = f"""Target URL: {url}
Extracted company info: {json.dumps(extracted, indent=2)}
Current year: 2026
Page language: {language}
IMPORTANT: {lang_instruction}

Analyze this competitor thoroughly. Use the tools available to you.
When you have enough information, call final_report with the complete analysis."""

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": context},
        ]

        while self.step_count < settings.max_react_steps:
            self.step_count += 1
            llm_output = await self._call_llm(messages)
            logger.info(f"=== LLM OUTPUT (step {self.step_count}) ===")
            logger.info(llm_output[:600])
            action, action_input = await self._parse_action(llm_output)

            step_entry = {
                "step": self.step_count,
                "action": action,
                "input": action_input,
            }

            if action == "final_report":
                report = AnalysisReport(
                    company_name=action_input.get("company_name", company_name),
                    summary=action_input.get("summary", ""),
                    strengths=action_input.get("strengths", []),
                    weaknesses=action_input.get("weaknesses", []),
                    recent_moves=action_input.get("recent_moves", []),
                    market_position=action_input.get("market_position", ""),
                    recommendations=action_input.get("recommendations", []),
                    source_urls=action_input.get("source_urls", []),
                )

                await pool.execute(
                    """INSERT INTO competitor_cache
                       (url, company_name, cache_data, embedding)
                       VALUES ($1, $2, $3::jsonb, NULL)
                       ON CONFLICT (url) DO UPDATE SET
                       cache_data = $3::jsonb, last_scraped_at = NOW()""",
                    url,
                    report.company_name,
                    report.model_dump_json(),
                )

                return report

            try:
                observation = await execute_tool(action, action_input)
                step_entry["observation"] = str(observation)[:500]
            except Exception as e:
                observation = f"Tool error: {e}"
                step_entry["observation"] = observation

            messages.append({"role": "assistant", "content": llm_output})
            messages.append({
                "role": "user",
                "content": f"Observation: {json.dumps(observation, default=str)[:2000]}\n\nContinue analyzing.",
            })
            self.steps.append(step_entry)

        return AnalysisReport(
            company_name=company_name,
            summary="Analysis stopped: maximum steps reached. The page may be a JavaScript application (SPA) that couldn't be fully scraped. Try a Wikipedia URL or a news article instead.",
            recommendations=["Try a Wikipedia URL for more complete information", "Try a news article URL"],
        )
