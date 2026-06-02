from fastapi import APIRouter, HTTPException
import httpx
from bs4 import BeautifulSoup

from ..models.schemas import RadarRequest, RadarResponse
from ..agent.react_loop import ReActAgent
from ..db.postgres import get_pool

router = APIRouter(prefix="/api", tags=["radar"])


@router.post("/radar")
async def radar_analyze(req: RadarRequest) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36"
                )
            }
            resp = await client.get(req.url, headers=headers)
            resp.raise_for_status()

        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()
        text = "\n".join(
            line.strip()
            for line in soup.get_text(separator="\n", strip=True).splitlines()
            if line.strip()
        )[:8000]
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch URL: {e}")

    agent = ReActAgent(
        user_id=req.user_id,
        api_key=req.api_key,
    )
    known_name = req.notes or req.company_name
    report = await agent.run(req.url, text, known_name)

    pool = get_pool()
    await pool.execute(
        """INSERT INTO research_history
           (user_id, url, company_name, summary, analysis, embedding)
           VALUES ($1, $2, $3, $4, $5::jsonb, NULL)""",
        req.user_id,
        req.url,
        report.company_name,
        report.summary,
        report.model_dump_json(),
    )

    return {
        "request_id": agent.request_id,
        "status": "completed",
        "steps": agent.steps,
        "report": report.model_dump(),
    }


@router.get("/history")
async def get_history(user_id: str = "default", limit: int = 20):
    pool = get_pool()
    rows = await pool.fetch(
        """SELECT id, url, company_name, summary, created_at
           FROM research_history
           WHERE user_id = $1
           ORDER BY created_at DESC
           LIMIT $2""",
        user_id,
        limit,
    )
    return [dict(r) for r in rows]


@router.get("/health")
async def health():
    return {"status": "ok"}
