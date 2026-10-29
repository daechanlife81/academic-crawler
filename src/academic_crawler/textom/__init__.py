"""TEXTOM 계정 연동. 기본으로 숨기고 ACRAWL_TEXTOM=1 일 때만 웹·CLI·MCP 에 드러난다."""

import os

from dotenv import dotenv_values, find_dotenv


def enabled() -> bool:
    # stdio MCP 는 .env 를 불러오기 전에 도구를 고른다 → 환경변수가 없으면 .env 파일 값을 본다
    value = os.environ.get("ACRAWL_TEXTOM")
    if value is None:
        value = dotenv_values(find_dotenv()).get("ACRAWL_TEXTOM")
    return value == "1"
