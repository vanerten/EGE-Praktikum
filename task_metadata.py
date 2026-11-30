"""Учительские метки заданий, не влияющие на ответы и оценивание."""

import json

from fastapi import HTTPException


def metadata_values(values):
    topics = values.get('topics', [])
    if isinstance(topics, str):
        try:
            topics = (
                json.loads(topics)
                if topics.lstrip().startswith('[')
                else [topic for topic in topics.split(',') if topic.strip()]
                if topics.strip()
                else []
            )
        except (ValueError, RecursionError):
            raise HTTPException(400, 'Темы: список строк или темы через запятую') from None
    if not isinstance(topics, list) or len(topics) > 20:
        raise HTTPException(400, 'Не более 20 тем задания')
    clean, seen = [], set()
    for topic in topics:
        if (
            not isinstance(topic, str)
            or ',' in topic
            or not 1 <= len(topic.strip()) <= 60
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in topic)
        ):
            raise HTTPException(400, 'Тема: 1–60 символов без запятых и переносов строк')
        topic = ' '.join(topic.split())
        if topic.casefold() not in seen:
            clean.append(topic)
            seen.add(topic.casefold())
    difficulty = values.get('difficulty', '')
    minutes = values.get('estimated_minutes')
    if minutes == '':
        minutes = None
    if isinstance(minutes, str) and len(minutes) <= 4 and minutes.isdecimal():
        minutes = int(minutes)
    if difficulty not in ('', 'basic', 'medium', 'hard') or (
        minutes is not None and (type(minutes) is not int or not 1 <= minutes <= 1440)
    ):
        raise HTTPException(
            400, 'Сложность: basic/medium/hard или пусто; время: 1–1440 минут или пусто'
        )
    return json.dumps(clean, ensure_ascii=False), difficulty, minutes


def save_metadata(c, tid, values):
    c.execute(
        'UPDATE tasks SET topics=?,difficulty=?,estimated_minutes=? WHERE id=?',
        (*metadata_values(values), tid),
    )
