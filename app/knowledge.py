import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .content import CONTENT

ROOT = Path(__file__).parent / "knowledge"
ADVENTURE = "white_oak"
SUBJECTS = {"player", "entrance_guard", "host_internal", "villager"}
ENTITIES = set(CONTENT["scenes"]) | {
    target for scene in CONTENT["scenes"].values() for target in scene["targets"]
}
FLAGS = {"entrance_open", "door_open", "guard_alert"}
ALIASES = {"岗哨": "看守", "守卫": "看守", "执勤": "看守", "书记员": "抄写员",
           "修理": "修缮", "修复": "修缮", "石头柱子": "石柱", "大厅": "前厅"}
LEXICAL_VERSION = "nfkc-bigrams-aliases-1"
CHUNK_VERSION = "markdown-paragraphs-1"


class KnowledgeError(RuntimeError):
    pass


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    adventure: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    title: str = Field(min_length=1)
    kind: Literal["fact", "rumor", "opinion"]
    entities: list[str]
    audience: list[str] = Field(min_length=1)
    required_facts: list[str]
    required_flags: list[str]
    attribution: str = Field(min_length=1)


@dataclass(frozen=True)
class Chunk:
    id: str
    entry: dict
    source: str
    headings: list[str]
    start: int
    end: int
    text: str
    hash: str

    def evidence(self):
        return {"id": self.id, "title": self.entry["title"], "kind": self.entry["kind"],
                "attribution": self.entry["attribution"], "excerpt": self.text,
                "source": self.source, "headings": self.headings, "lines": [self.start, self.end]}


@dataclass(frozen=True)
class Scope:
    adventure: str = ADVENTURE
    subject: str = "player"
    facts: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()
    internal: bool = False
    entities: tuple[str, ...] = ()

    def allows(self, chunk):
        entry = chunk.entry
        return (
            self.subject in SUBJECTS
            and entry["adventure"] == self.adventure
            and self.subject in entry["audience"]
            and (self.internal if self.subject == "host_internal" else "player" in entry["audience"])
            and set(entry["required_facts"]) <= self.facts
            and set(entry["required_flags"]) <= self.flags
        )

    def fingerprint(self):
        return digest(json.dumps([self.adventure, self.subject, sorted(self.facts),
                                  sorted(self.flags), self.internal, self.entities]))[:16]


def source_files(root):
    root = root.resolve()
    files = {}
    for path in sorted(root.rglob("*.md")):
        if not path.resolve().is_relative_to(root):
            raise KnowledgeError("知识源路径超出目录。")
        files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    if not files:
        raise KnowledgeError("知识目录没有 Markdown 条目。")
    return files


def source_hash(files):
    return digest(json.dumps({name: digest(text) for name, text in files.items()}, sort_keys=True))


def load_chunks(files, limit=360):
    if limit < 64:
        raise KnowledgeError("分块长度至少为 64 个字符。")
    seen = set()
    chunks = []
    for name, source in files.items():
        lines = source.splitlines()
        try:
            if len(lines) < 4 or lines[0] != "---" or lines[2] != "---":
                raise ValueError("首三行须为 ---、单行 JSON 元数据、---")
            entry = Entry.model_validate_json(lines[1]).model_dump()
            if (entry["id"] in seen or not set(entry["audience"]) <= SUBJECTS
                    or not set(entry["entities"]) <= ENTITIES
                    or not set(entry["required_facts"]) <= set(CONTENT["facts"])
                    or not set(entry["required_flags"]) <= FLAGS):
                raise ValueError("重复 ID 或未知受众、实体、解锁条件")
            seen.add(entry["id"])
            if not any(line.strip() and not line.startswith("#") for line in lines[3:]):
                raise ValueError("缺少正文")
        except ValueError as error:
            raise KnowledgeError(f"{name}: {error}") from error
        headings = []
        paragraph = []
        ordinal = 0

        def flush():
            nonlocal ordinal
            if not paragraph:
                return
            body = "\n".join(line for _, line in paragraph)
            line_numbers = [number for number, line in paragraph for _ in range(len(line) + 1)]
            offset = 0
            while offset < len(body):
                end = min(offset + limit, len(body))
                if end < len(body):
                    boundary = max(body.rfind(mark, offset, end) for mark in ("。", "！", "？", "\n"))
                    if boundary >= offset + limit // 2:
                        end = boundary + 1
                text = body[offset:end].strip()
                if text:
                    ordinal += 1
                    chunks.append(Chunk(f"{entry['id']}:{ordinal}", entry, name, headings.copy(),
                                        line_numbers[offset], line_numbers[end - 1], text, digest(text)))
                offset = end
            paragraph.clear()

        for number, line in enumerate(lines[3:], 4):
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            if heading or not line.strip():
                flush()
                if heading:
                    headings = headings[:len(heading[1]) - 1] + [heading[2]]
            else:
                paragraph.append((number, line))
        flush()
    return chunks


def tokens(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    for alias, canonical in ALIASES.items():
        text = text.replace(alias, canonical)
    result = []
    for segment in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text):
        if re.fullmatch(r"[a-z0-9]+", segment) or len(segment) == 1:
            result.append(segment)
        else:
            result.extend(segment[index:index + 2] for index in range(len(segment) - 1))
    return result


def chunk_terms(chunk):
    title = chunk.entry["title"]
    return Counter(tokens(f"{title} {title} {chunk.entry['attribution']} {chunk.text}"))


def lexical(query, candidates):
    wanted = set(tokens(query))
    if not candidates or not wanted:
        return {}
    average = sum(sum(terms.values()) for _, terms, _ in candidates) / len(candidates)
    frequency = Counter(term for _, terms, _ in candidates for term in wanted & terms.keys())
    scores = {}
    for chunk, terms, _ in candidates:
        length_norm = 1.2 * (0.25 + 0.75 * sum(terms.values()) / max(1, average))
        score = sum(
            math.log1p((len(candidates) - frequency[term] + 0.5) / (frequency[term] + 0.5))
            * terms[term] * 2.2 / (terms[term] + length_norm)
            for term in sorted(wanted & terms.keys())
        )
        if score:
            scores[chunk.id] = score
    return scores


def is_followup(question):
    compact = re.sub(r"[\s，。？！,.?!]+", "", question)
    return len(compact) <= 12 and bool(re.search(
        r"^(那|他|她|它|这件事|后来|然后)|^为什么(?:呢|呀)?$", compact
    ))


def build_query(question, previous_questions):
    if is_followup(question):
        anchor = next((value for value in reversed(previous_questions) if not is_followup(value)), None)
        return f"{question} {anchor[:240]}" if anchor else None
    return question


def resolve_query(question, dialogue):
    if not is_followup(question) or re.match(r"^那(?:个)?(?:抄写员|看守|告示牌|礼拜堂)", question):
        return question, {"method": "direct", "history": [], "clarified": False}
    recent = dialogue[-6:]
    anchors = [message for message in recent if message["role"] == "user"
               and not is_followup(message["content"])]
    if not anchors:
        return None, {"method": "clarify", "history": [], "clarified": True}
    anchor = anchors[-1]
    answer = recent[-1] if recent[-1]["role"] == "assistant" else {}
    citations = answer.get("citations", [])
    refs = [{"role": "user", "question": anchor["content"][:240]}]
    if answer:
        refs.append({"role": "assistant", "source_ids": [item["id"] for item in citations]})
    notes = {"method": "clarify", "history": refs, "clarified": True}
    question_tail = re.sub(r"[\s，。？！,.?!]+", "", question)
    person_reference = re.match(r"^(那个人|那人|他|她)", question_tail)
    if person_reference:
        text = answer.get("content", "")
        evidence = " ".join(item["excerpt"] for item in citations)
        possible = []
        for name in ("马洛", "伊芙"):
            if name in text and name in evidence:
                possible.append(name)
        for pattern, label in [(r"有人撬坏(?:了)?石柱", "曾撬坏石柱的人")]:
            if re.search(pattern, text) and re.search(pattern, evidence):
                if question_tail.startswith(("那个人", "那人")):
                    possible = [label]
                else:
                    possible.append(label)
        if len(possible) != 1:
            return None, notes
        return f"{question} {possible[0]}", {**notes, "method": "cited_dialogue", "clarified": False,
                                            "referent": possible[0]}
    return f"{question} {anchor['content'][:240]}", {**notes, "method": "previous_question", "clarified": False}
