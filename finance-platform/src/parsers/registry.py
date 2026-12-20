from __future__ import annotations

from parsers.base import Parser


def get_parser(parser_name: str) -> Parser:
    if parser_name == "email_text":
        from parsers.email_text import EmailTextParser

        return EmailTextParser()
    if parser_name == "email_smbc_debit":
        from parsers.email_smbc_debit import EmailSmbcDebitParser

        return EmailSmbcDebitParser()
    if parser_name == "email_html":
        from parsers.email_html import EmailHtmlParser

        return EmailHtmlParser()
    raise ValueError(f"unknown parser: {parser_name}")
