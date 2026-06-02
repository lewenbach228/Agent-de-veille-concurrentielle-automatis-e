from pydantic import BaseModel, Field


class RadarRequest(BaseModel):
    url: str = Field(
        ...,
        description="URL de la page/article à analyser",
        examples=["https://example.com/competitor"],
    )
    company_name: str | None = Field(
        None,
        description="Nom du concurrent (optionnel, sinon extrait auto)",
    )
    notes: str | None = Field(
        None,
        description="Contexte optionnel (prioritaire sur company_name)",
    )
    user_id: str = Field(
        "default",
        description="Identifiant utilisateur (BYOK)",
    )
    api_key: str | None = Field(
        None,
        description="Clé API OpenAI personnelle (BYOK)",
    )


class RadarResponse(BaseModel):
    request_id: str
    status: str
    summary: str | None = None
    analysis: dict | None = None
    steps: list[dict] = []


class ResearchResult(BaseModel):
    url: str
    title: str
    content_snippet: str
    source: str
    relevance_score: float = 0.0


class AnalysisReport(BaseModel):
    company_name: str
    summary: str
    strengths: list[str] = []
    weaknesses: list[str] = []
    recent_moves: list[str] = []
    market_position: str = ""
    recommendations: list[str] = []
    source_urls: list[str] = []
