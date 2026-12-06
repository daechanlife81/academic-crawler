"""Answer operations always belong to one persistent web server."""

import re
from pathlib import Path
from typing import Annotated

import typer

from .discovery_cli import (
    DEFAULT_SERVER,
    _job_api,
    _json,
    _json_output,
    _search_id,
    _wait_job,
)

app = typer.Typer(no_args_is_help=True, help="근거 기반 답변 · 초안 생성과 유료 인용 판정은 별도 승인")


def _request(method, path="", *, server, **kwargs):
    return _job_api(method, "/api/answers" + path, server=server, **kwargs)


@app.command("prepare")
def prepare(search_id: str, question: Annotated[str, typer.Option("--question")],
            rank: Annotated[list[int] | None, typer.Option("--rank", min=1, max=100)] = None,
            mask_term: Annotated[list[str] | None, typer.Option("--mask-term")] = None,
            server: str = DEFAULT_SERVER):
    _search_id(search_id)
    _json(_request("POST", "/prepare", server=server, json={"search_id": search_id, "question": question,
                                                          "ranks": rank, "mask_terms": mask_term or []}).json())


@app.command("list")
def history(server: str = DEFAULT_SERVER):
    _json(_request("GET", server=server).json())


@app.command("show")
def show(answer_id: str, server: str = DEFAULT_SERVER):
    _search_id(answer_id)
    _json(_request("GET", f"/{answer_id}", server=server).json())


@app.command("export")
def export(answer_id: str, output: Path, server: str = DEFAULT_SERVER):
    _search_id(answer_id)
    _json_output(output)
    response = _request("GET", f"/{answer_id}/export", server=server)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(response.content)
    _json({"path": str(output.resolve())})


def _execute(answer_id, stage, input_hash, request_budget, server, max_usd=None):
    _search_id(answer_id)
    if not re.fullmatch(r"[0-9a-f]{64}", input_hash):
        raise typer.BadParameter("--input-hash는 준비된 64자리 SHA-256이어야 합니다.")
    saved = _request("GET", f"/{answer_id}", server=server).json()
    prepared = saved["prepared"] if stage == "generate" else saved.get("verification")
    if not prepared or prepared["input_hash"] != input_hash:
        raise typer.BadParameter("준비된 해당 단계의 정확한 해시가 필요합니다.")
    _json(prepared)
    typer.echo("초안 원문은 Codex(OpenAI)로, Codex 실패 때는 Claude(Anthropic)로 전송됩니다. USD는 Jev만 포함합니다. Codex 크레딧·Claude 유료 크레딧은 별도 사용됩니다. 초안은 검증 전이며 판정 완료도 사실 보장은 아닙니다.")
    typer.echo(f"승인 요청 상한: {request_budget} · Jev USD 상한: {max_usd if max_usd is not None else 0}")
    if not typer.confirm("표시된 정확한 마스킹 payload와 사용량으로 이 단계를 한 번 실행할까요?"):
        raise typer.Exit(1)
    body = {"approved": True, "input_hash": input_hash, "request_budget": request_budget}
    if max_usd is not None:
        body["max_usd"] = max_usd
    started = _request("POST", f"/{answer_id}/{stage}", server=server, json=body).json()
    _json(started)
    _wait_job(started["job_id"], server)
    result = _request("GET", f"/{answer_id}", server=server).json()
    _json(result)
    if result["state"] in ("error", "partial", "interrupted", "unknown"):
        raise typer.Exit(1)


@app.command("generate")
def generate(answer_id: str, input_hash: Annotated[str, typer.Option("--input-hash")],
             request_budget: Annotated[int, typer.Option("--request-budget", min=0, max=2)],
             server: str = DEFAULT_SERVER):
    _execute(answer_id, "generate", input_hash, request_budget, server)


@app.command("verify")
def verify(answer_id: str, input_hash: Annotated[str, typer.Option("--input-hash")],
           request_budget: Annotated[int, typer.Option("--request-budget", min=0, max=3)],
           max_usd: Annotated[float, typer.Option("--max-usd", min=0)], server: str = DEFAULT_SERVER):
    _execute(answer_id, "verify", input_hash, request_budget, server, max_usd)
