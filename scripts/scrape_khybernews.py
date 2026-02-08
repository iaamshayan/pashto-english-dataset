#!/usr/bin/env python3
"""Scrape Khyber News articles and build parallel Pashto/English sentence pairs."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Iterable, Optional


@dataclass
class Post:
    post_id: int
    lang: str
    title: str
    link: str
    content: str
    translations: dict


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []

    def handle_data(self, data: str) -> None:
        cleaned = data.strip()
        if cleaned:
            self.chunks.append(cleaned)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"p", "br", "li"}:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "li"}:
            self.chunks.append("\n")

    def get_text(self) -> str:
        text = " ".join(self.chunks)
        text = re.sub(r"\s+\n", "\n", text)
        text = re.sub(r"\n\s+", "\n", text)
        text = re.sub(r"\s{2,}", " ", text)
        return text.strip()


def fetch_url(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; KhyberNewsScraper/1.0)",
            "Accept": "application/json,text/html,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def build_endpoint(base_url: str, endpoint: str) -> str:
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", endpoint.lstrip("/"))


def parse_posts(payload: list, lang: str) -> list[Post]:
    posts: list[Post] = []
    for item in payload:
        posts.append(
            Post(
                post_id=int(item.get("id")),
                lang=lang,
                title=html.unescape(item.get("title", {}).get("rendered", "")).strip(),
                link=item.get("link", ""),
                content=item.get("content", {}).get("rendered", ""),
                translations=item.get("translations", {}),
            )
        )
    return posts


def iter_posts(
    base_url: str,
    endpoint: str,
    lang: str,
    lang_param: Optional[str],
    per_page: int,
    max_pages: int,
) -> Iterable[Post]:
    page = 1
    total_pages = None
    while max_pages is None or page <= max_pages:
        query = {"per_page": per_page, "page": page}
        if lang_param:
            query[lang_param] = lang
        url = build_endpoint(base_url, endpoint)
        url = f"{url}?{urllib.parse.urlencode(query)}"
        try:
            payload_bytes = fetch_url(url)
        except Exception as exc:
            raise RuntimeError(f"Failed to fetch {url}: {exc}") from exc
        payload = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(payload, list):
            raise RuntimeError(f"Unexpected response for {url}: {payload}")
        if not payload:
            break
        for post in parse_posts(payload, lang):
            yield post
        if total_pages is None:
            total_pages = page
        page += 1


def html_to_text(content: str) -> str:
    extractor = TextExtractor()
    extractor.feed(content)
    extractor.close()
    return extractor.get_text()


def split_sentences(text: str, lang: str) -> list[str]:
    if not text:
        return []
    normalized = text.replace("\r", "\n")
    normalized = re.sub(r"\n{2,}", "\n", normalized)
    if lang.lower().startswith("ps"):
        boundary = r"([\.\!\?\u061f\u06d4])"
    else:
        boundary = r"([\.\!\?])"
    parts = re.split(boundary, normalized)
    sentences: list[str] = []
    buffer = ""
    for chunk in parts:
        if re.fullmatch(boundary, chunk):
            buffer += chunk
            sentence = buffer.strip()
            if sentence:
                sentences.append(sentence)
            buffer = ""
        else:
            buffer += chunk
    trailing = buffer.strip()
    if trailing:
        sentences.append(trailing)
    return [sentence.strip() for sentence in sentences if sentence.strip()]


def align_sentences(a_sentences: list[str], b_sentences: list[str]) -> list[tuple[str, str]]:
    pair_count = min(len(a_sentences), len(b_sentences))
    return list(zip(a_sentences[:pair_count], b_sentences[:pair_count]))


def ensure_dir(path: str) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)


def build_parallel_dataset(
    posts_a: dict[int, Post],
    posts_b: dict[int, Post],
    lang_a: str,
    lang_b: str,
) -> list[dict]:
    dataset: list[dict] = []
    for post in posts_a.values():
        translation_id = post.translations.get(lang_b)
        if not translation_id:
            continue
        translated_post = posts_b.get(int(translation_id))
        if not translated_post:
            continue
        text_a = html_to_text(post.content)
        text_b = html_to_text(translated_post.content)
        sentences_a = split_sentences(text_a, lang_a)
        sentences_b = split_sentences(text_b, lang_b)
        for src, tgt in align_sentences(sentences_a, sentences_b):
            dataset.append(
                {
                    "source_lang": lang_a,
                    "target_lang": lang_b,
                    "source_sentence": src,
                    "target_sentence": tgt,
                    "source_url": post.link,
                    "target_url": translated_post.link,
                    "source_title": post.title,
                    "target_title": translated_post.title,
                }
            )
    return dataset


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape Khyber News articles and generate Pashto-English sentence pairs.",
    )
    parser.add_argument("--base-url", default="https://khybernews.tv", help="Base site URL")
    parser.add_argument(
        "--endpoint",
        default="/wp-json/wp/v2/posts",
        help="WordPress REST posts endpoint",
    )
    parser.add_argument("--lang-a", default="en", help="Source language code")
    parser.add_argument("--lang-b", default="ps", help="Target language code")
    parser.add_argument(
        "--lang-param",
        default="lang",
        help="Query parameter used for language filtering (set empty to disable)",
    )
    parser.add_argument("--per-page", type=int, default=50, help="Posts per page")
    parser.add_argument(
        "--max-pages",
        type=int,
        default=5,
        help="Maximum number of pages to fetch",
    )
    parser.add_argument(
        "--output",
        default="data/khybernews_parallel.jsonl",
        help="Output JSONL path",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    lang_param = args.lang_param or None
    posts_a = {}
    posts_b = {}

    for post in iter_posts(
        args.base_url,
        args.endpoint,
        args.lang_a,
        lang_param,
        args.per_page,
        args.max_pages,
    ):
        posts_a[post.post_id] = post

    for post in iter_posts(
        args.base_url,
        args.endpoint,
        args.lang_b,
        lang_param,
        args.per_page,
        args.max_pages,
    ):
        posts_b[post.post_id] = post

    dataset = build_parallel_dataset(posts_a, posts_b, args.lang_a, args.lang_b)
    if not dataset:
        print("No parallel sentences found. Check language codes or endpoint settings.")
        return 1

    ensure_dir(args.output)
    with open(args.output, "w", encoding="utf-8") as handle:
        for row in dataset:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"Wrote {len(dataset)} sentence pairs to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
