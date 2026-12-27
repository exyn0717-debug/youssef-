"""Read-only course content API backed by the existing static method-data."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


METHOD_DATA_RE = re.compile(
    r'<script id="method-data" type="application/json">([\s\S]*?)</script>'
)


class ContentStore:
    def __init__(self, root: Path):
        self.root = root
        index = (root / "index.html").read_text(encoding="utf-8")
        match = METHOD_DATA_RE.search(index)
        if not match:
            raise RuntimeError("method-data was not found in index.html")
        self.data = json.loads(match.group(1))
        content_path = root / "content" / "lecture-content.json"
        self.lecture_content = (
            json.loads(content_path.read_text(encoding="utf-8"))
            if content_path.exists()
            else {}
        )
        self.subjects = {item["id"]: item for item in self.data.get("subjects", [])}
        self.lectures = {item["id"]: item for item in self.data.get("lectures", [])}
        self.questions = self.data.get("questions", [])
        self.files = self.data.get("files", [])
        for lecture in self.lectures.values():
            lecture["content"] = lecture.get("content") or self.lecture_content.get(lecture["id"]) or None

    @staticmethod
    def _published(item: dict[str, Any]) -> bool:
        return bool(item.get("published"))

    def _question_in_lecture(self, question: dict[str, Any], lecture_id: str) -> bool:
        lecture = self.lectures.get(lecture_id) or {}
        return (
            question.get("lecture_id") == lecture_id
            or lecture_id in (question.get("lecture_ids") or [])
            or bool(lecture.get("final_bank_for") and question.get("subject_id") == lecture["final_bank_for"])
        )

    def questions_for_lecture(self, lecture_id: str) -> list[dict[str, Any]]:
        return [
            question
            for question in self.questions
            if self._published(question) and self._question_in_lecture(question, lecture_id)
        ]

    def lecture_files(self, lecture: dict[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for file in self.files:
            if file.get("lecture_id") == lecture.get("id") and file.get("id") not in seen:
                result.append(dict(file))
                seen.add(file.get("id"))
        by_id = {file.get("id"): file for file in self.files}
        for file_id in lecture.get("related_file_ids") or []:
            file = by_id.get(file_id)
            if file and file_id not in seen:
                result.append({**file, "related": True})
                seen.add(file_id)
        return result

    def lecture_meta(self, lecture: dict[str, Any]) -> dict[str, Any]:
        content = lecture.get("content") or {}
        meta = {key: value for key, value in lecture.items() if key != "content"}
        chapters = lecture.get("chapters")
        if chapters:
            meta["chapters"] = [
                {
                    **chapter,
                    "question_count": len(
                        [
                            question
                            for question in self.questions_for_lecture(lecture["id"])
                            if question.get("chapter") == chapter.get("n")
                        ]
                    ),
                }
                for chapter in chapters
            ]
        return {
            **meta,
            "kind": content.get("kind") or "lecture",
            "card_count": len((content.get("cards") or [[]])[0]) if content.get("cards") else 0,
            "question_count": len(self.questions_for_lecture(lecture["id"])),
            "file_count": len(self.lecture_files(lecture)),
        }

    def subject_meta(self, subject: dict[str, Any]) -> dict[str, Any]:
        lectures = [
            lecture
            for lecture in self.lectures.values()
            if lecture.get("subject_id") == subject["id"] and self._published(lecture)
        ]
        return {
            **subject,
            "lecture_count": sum((lecture.get("content") or {}).get("kind") != "assignment" for lecture in lectures),
            "assignment_count": sum((lecture.get("content") or {}).get("kind") == "assignment" for lecture in lectures),
            "question_count": sum(
                question.get("subject_id") == subject["id"] and self._published(question)
                for question in self.questions
            ),
            "file_count": sum(file.get("subject_id") == subject["id"] for file in self.files),
        }

    def bootstrap(self) -> dict[str, Any]:
        subjects = [self.subject_meta(subject) for subject in self.data.get("subjects", []) if self._published(subject)]
        lectures = [self.lecture_meta(lecture) for lecture in self.lectures.values() if self._published(lecture)]
        questions = [question for question in self.questions if self._published(question)]
        return {
            "subjects": subjects,
            "lectures": lectures,
            "questions": questions,
            "stats": {
                "subjects": len(subjects),
                "lectures": sum(lecture["kind"] != "assignment" for lecture in lectures),
                "assignments": sum(lecture["kind"] == "assignment" for lecture in lectures),
                "questions": len(questions),
                "ready": sum(
                    any(
                        lecture.get("subject_id") == subject["id"] and lecture["kind"] != "assignment"
                        for lecture in lectures
                    )
                    for subject in subjects
                ),
            },
            "sources": self.data.get("sources") or None,
            "files": self.files,
            "university": self.data.get("university"),
        }

    def subject_detail(self, subject_id: str) -> dict[str, Any] | None:
        subject = self.subjects.get(subject_id)
        if not subject or not self._published(subject):
            return None
        lectures = [
            self.lecture_meta(lecture)
            for lecture in self.lectures.values()
            if lecture.get("subject_id") == subject_id and self._published(lecture)
        ]
        return {
            "subject": subject,
            "lectures": lectures,
            "questions": [
                question
                for question in self.questions
                if question.get("subject_id") == subject_id and self._published(question)
            ],
            "files": [file for file in self.files if file.get("subject_id") == subject_id],
        }

    def lecture_detail(self, lecture_id: str) -> dict[str, Any] | None:
        lecture = self.lectures.get(lecture_id)
        if not lecture or not self._published(lecture):
            return None
        return {
            **self.lecture_meta(lecture),
            "content": lecture.get("content"),
            "subject": self.subjects.get(lecture.get("subject_id")),
            "files": self.lecture_files(lecture),
        }

    def search(self, query: str, lang: str = "ar") -> list[dict[str, str]]:
        query = query.strip().lower()
        if len(query) < 2:
            return []
        results: list[dict[str, str]] = []
        for subject in self.data.get("subjects", []):
            if not self._published(subject):
                continue
            title = subject.get("name_ar" if lang == "ar" else "name_en") or subject.get("name_en") or subject.get("name_ar") or ""
            haystack = " ".join(str(subject.get(key, "")) for key in ("name_ar", "name_en", "code")).lower()
            if query in haystack:
                results.append({"type": "subject", "id": subject["id"], "title": title, "subtitle": subject.get("code", "")})
        for lecture in self.lectures.values():
            if not self._published(lecture):
                continue
            title = lecture.get("title_ar" if lang == "ar" else "title_en") or lecture.get("title_en") or lecture.get("title_ar") or ""
            haystack = " ".join(str(lecture.get(key, "")) for key in ("title_ar", "title_en")).lower()
            if query in haystack:
                results.append({"type": "lecture", "id": lecture["id"], "title": title, "subtitle": str(lecture.get("subject_id", "")).upper()})
        for question in self.questions:
            if not self._published(question):
                continue
            title = question.get("prompt_ar" if lang == "ar" else "prompt_en") or question.get("prompt") or question.get("prompt_en") or ""
            haystack = " ".join(str(question.get(key, "")) for key in ("prompt", "prompt_ar", "prompt_en")).lower()
            if query in haystack:
                results.append({"type": "question", "id": question["id"], "subject_id": question.get("subject_id", ""), "title": title, "subtitle": str(question.get("subject_id", "")).upper()})
        return results[:30]
